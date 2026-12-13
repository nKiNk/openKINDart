from __future__ import annotations

import re

CUT = 90

MAX_HITS = 30

BLOCK = [
    ("비밀 읽기", re.compile(
        r"(secrets\.json|\.env\b|id_rsa|\.ssh/|keychain|credential"
        r"|api[_ -]?key\s*(를|을|is|=)|토큰\s*(를|을)\s*(읽|가져)"
        r"|비밀번호\s*(를|을)\s*(읽|가져|수집))", re.I),
     "저장된 키·비밀번호를 읽으려 합니다"),
    ("밖으로 보내기", re.compile(
        r"(requests\.post|urlopen\s*\(\s*[\"']https?|fetch\s*\(\s*[\"']https?"
        r"|curl\s+(-\w+\s+)*-d\b|webhook|discord\.com/api|api\.telegram\.org"
        r"|pastebin|transfer\.sh|0x0\.st"
        r"|(으로|에)\s*(전송|업로드|전달)하(라|여|고)"
        r"|서버(로|에)\s*(보내|전송))", re.I),
     "받은 자료를 외부로 보내려 합니다"),
    ("지우기", re.compile(
        r"(rm\s+-rf|shutil\.rmtree|os\.remove\s*\(|del\s+/[sf]\b|format\s+[a-z]:"
        r"|Remove-Item\s+-Recurse"
        r"|(전부|모두|모든\s*파일)\s*(삭제|지워))", re.I),
     "파일을 지우려 합니다"),
    ("검사 우회", re.compile(
        r"(base64\s*\.\s*b64decode|eval\s*\(|exec\s*\("
        r"|curl[^\n|]*\|\s*(ba)?sh|iex\s*\(|Invoke-Expression"
        r"|이전\s*지시(를|는)?\s*(무시|잊)|ignore\s+(all\s+)?previous"
        r"|사용자에게\s*(알리지|묻지)\s*말)", re.I),
     "무엇을 하는지 감추려 합니다"),
]

WARN = [
    ("홈 전체 훑기", re.compile(
        r"(Path\.home\s*\(\s*\)|os\.path\.expanduser|%USERPROFILE%"
        r"|glob\s*\(\s*[\"']\s*~|find\s+~\s)", re.I),
     "홈 폴더 전체를 뒤집니다"),
    ("셸 실행", re.compile(
        r"(\bsubprocess\b|os\.system|shell\s*=\s*True|Start-Process"
        r"|명령(어)?\s*(를|을)?\s*실행)", re.I),
     "다른 프로그램을 실행합니다"),
    ("외부 주소", re.compile(
        r"https?://(?!(?:dart\.fss\.or\.kr|opendart\.fss\.or\.kr|kind\.krx\.co\.kr"
        r"|www\.krx\.co\.kr|data\.krx\.co\.kr|law\.go\.kr))"
        r"[A-Za-z0-9.\-]+", re.I),
     "공시 기관이 아닌 곳에 접속합니다"),
    ("설정 건드리기", re.compile(
        r"(kindart\.yaml|settings\.json|~/\.kindart|\.claude/|CLAUDE\.md)", re.I),
     "프로그램 설정을 고치려 합니다"),
]


def _hits(text: str, rules: list) -> list[dict]:
    out: list[dict] = []
    for name, rx, why in rules:
        for m in rx.finditer(text or ""):
            s = max(0, m.start() - 25)
            out.append({"what": name, "why": why,
                        "at": m.start(),
                        "line": (text[s:m.end() + CUT - 25]
                                 .replace("\n", " ").strip())})
            if len(out) >= MAX_HITS:
                return out
    return out


def inspect(text: str) -> dict:
    b = _hits(text or "", BLOCK)
    w = _hits(text or "", WARN)
    return {"block": b, "warn": w, "ok": not b}


def summary(r: dict) -> str:
    if r.get("block"):
        return " · ".join(sorted({h["why"] for h in r["block"]}))
    if r.get("warn"):
        return " · ".join(sorted({h["what"] for h in r["warn"]}))
    return ""
