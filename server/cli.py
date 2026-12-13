#!/usr/bin/env python3
from __future__ import annotations

def _kd_home():
    from core.config import home as _h
    return _h()


import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


def home() -> Path:
    return _kd_home()


KINDART_YAML = """# kindart 인프라 설정 — kindart init 생성 (수정 가능)
runner: {runner}          # LLM 실행 위치: local(이 컴퓨터) | none(사용 안 함)
engine: {engine}          # LLM 모델: anthropic | gemini  (local 일 때 사용)
workspace: {workspace}    # 워크스페이스 레포 클론 경로(문서·백데이터 정본)
storage: local            # local | s3 | gcs (P3)
auth: none                # none | google | oidc (P1+)
"""

COMPANY_YAML = """# 회사 설정 — kindart init 생성. 자사 값으로 채우세요.
# 이 값들이 공시 기한 계산·유사사례 비교 창의 기준이 됩니다.
name: {name}
slug: {slug}              # record_key 접두어 등 식별자 (영문 소문자)
corp_code: ""             # DART 고유번호(8자리) — 화면 '환경설정'에서 회사명으로 검색 가능
is_listed: true           # 상장사 여부 (false 면 상장 관련 절차·유사사례 비활성)
market: ""                # KOSPI | KOSDAQ | KONEX (상장사만)
listing_date: ""          # 상장일 YYYY-MM-DD — 유사사례 비교 창(상장 후 경과 구간) 기준
fiscal_year_end_month: 12 # 결산월 — 정기공시(사업·반기·분기) 기한 계산 기준
period_current: ""        # 당기 코드 (예: 2026H1)
"""


def cmd_init(args) -> int:
    h = home()
    h.mkdir(parents=True, exist_ok=True)
    cfg, comp = h / "kindart.yaml", h / "company.yaml"
    if cfg.exists() and not args.force:
        print(f"이미 초기화됨: {cfg} (덮어쓰려면 --force)")
        return 0
    if args.non_interactive:
        name = args.company_name or "회사명"
        runner, engine = args.runner, args.engine
        workspace = args.workspace or str(h / "workspace")
    else:
        name = input("회사명: ").strip() or "회사명"
        workspace = input(f"워크스페이스 레포 클론 경로 [{h/'workspace'}]: ").strip() or str(h / "workspace")
        runner = input("LLM 사용 — local(이 컴퓨터에서 실행)/none(사용 안 함) [local]: ").strip() or "local"
        engine = input("LLM 모델 anthropic/gemini [anthropic]: ").strip() or "anthropic"
    slug = "".join(c for c in name.lower() if c.isalnum()) or "company"
    cfg.write_text(KINDART_YAML.format(runner=runner, engine=engine, workspace=workspace),
                   encoding="utf-8")
    comp.write_text(COMPANY_YAML.format(name=name, slug=slug), encoding="utf-8")
    ws = Path(workspace)
    if not ws.exists():
        ws.mkdir(parents=True, exist_ok=True)
        tpl = ROOT / "workspace-template"
        if tpl.exists():
            for f in tpl.rglob("*"):
                if f.is_file():
                    dst = ws / f.relative_to(tpl)
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(f, dst)
            print(f"워크스페이스 템플릿 복사: {ws}")
    print(f"✓ 초기화 완료: {cfg}\n  다음: kindart doctor 로 환경 점검")
    return 0


def _check(label: str, ok: bool | None, note: str = "") -> bool:
    mark = {True: "✅", False: "❌", None: "⚠️ "}[ok]
    print(f"{mark} {label}{' — ' + note if note else ''}")
    return ok is not False


def cmd_doctor(args) -> int:
    h = home()
    hard_ok = True
    hard_ok &= _check("설정(kindart.yaml)", (h / "kindart.yaml").exists(), str(h))
    hard_ok &= _check("회사 설정(company.yaml)", (h / "company.yaml").exists())
    try:
        import yaml
        cfg = yaml.safe_load((h / "kindart.yaml").read_text(encoding="utf-8")) or {}
    except Exception as e:
        _check("설정 파싱", False, str(e)[:60])
        return 1
    try:
        from core.codec import dsd_codec  # noqa: F401
        from core.revision import dsd_revision, dsd_locator  # noqa: F401
        from core.backdata import impact  # noqa: F401
        hard_ok &= _check("코어 모듈", True, "codec·revision·backdata")
    except Exception as e:
        hard_ok &= _check("코어 모듈", False, f"{type(e).__name__}: {e}"[:70])
    ws = Path(str(cfg.get("workspace") or ""))
    hard_ok &= _check("워크스페이스 경로", ws.exists(), str(ws))
    _check("git", shutil.which("git") is not None)
    if cfg.get("runner") == "local":
        eng = str(cfg.get("engine") or "anthropic")
        cli = {"anthropic": "claude", "gemini": "gemini"}.get(eng, eng)
        _check(f"LLM CLI({cli})", True if shutil.which(cli) else None,
               "" if shutil.which(cli) else "미설치 — LLM 없이도 코어 기능은 동작")
    _check("OPENDART_API_KEY", True if os.environ.get("OPENDART_API_KEY") else None,
           "" if os.environ.get("OPENDART_API_KEY") else "미설정 — 유사사례·픽스처 기능 제한")
    print("\n" + ("정상 — 서버를 시작할 수 있습니다." if hard_ok else "필수 항목 실패 — 위 ❌ 를 해결하세요."))
    return 0 if hard_ok else 1


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="kindart")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p_init = sub.add_parser("init", help="설정 생성(대화형 · --non-interactive)")
    p_init.add_argument("--non-interactive", action="store_true")
    p_init.add_argument("--company-name", default="")
    p_init.add_argument("--workspace", default="")
    p_init.add_argument("--runner", "--llm", dest="runner", default="local",
                        choices=["local", "none"], help="LLM 실행: local | none")
    p_init.add_argument("--engine", "--model", dest="engine", default="anthropic",
                        choices=["anthropic", "gemini"], help="LLM 모델")
    p_init.add_argument("--force", action="store_true")
    sub.add_parser("doctor", help="환경 헬스체크")
    args = ap.parse_args(argv)
    return {"init": cmd_init, "doctor": cmd_doctor}[args.cmd](args)


if __name__ == "__main__":
    raise SystemExit(main())
