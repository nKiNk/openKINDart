import hashlib
import zipfile
from pathlib import Path

EXTENSIONS = {".md", ".csv", ".json", ".png", ".svg", ".jpg", ".pdf", ".xlsx", ".dsd", ".ksd",
              ".hwpx", ".hwp", ".docx", ".pptx", ".txt", ".html"}


def snapshot(base):
    base = Path(base)
    out = {}
    for p in base.rglob("*"):
        rel = p.relative_to(base)
        if p.name in {"AGENTS.md", "CLAUDE.md", "GEMINI.md"} or any(x.startswith(".") or x in {"소스", "원문", "tools"} for x in rel.parts):
            continue
        if p.is_file() and p.suffix.lower() in EXTENSIONS:
            with p.open("rb") as stream:
                out[rel.as_posix()] = hashlib.file_digest(stream, "sha256").hexdigest()
    return out


def changed(base, before):
    return [{"path": path, "sha256": sha} for path, sha in snapshot(base).items()
            if before.get(path) != sha]


PACKAGE_PARTS = {".xlsx": "xl/workbook.xml", ".hwpx": "Contents/content.hpf",
                 ".docx": "word/document.xml", ".pptx": "ppt/presentation.xml"}


def valid_output(path):
    suffix = path.suffix.lower()
    try:
        if not path.stat().st_size:
            return False
        if suffix in PACKAGE_PARTS:
            with zipfile.ZipFile(path) as archive:
                return archive.getinfo(PACKAGE_PARTS[suffix]).file_size > 0 and not archive.testzip()
        if suffix == ".pdf":
            with path.open("rb") as stream:
                return stream.read(5) == b"%PDF-"
        return True
    except (ValueError, OSError, KeyError, zipfile.BadZipFile, RuntimeError):
        return False


def research_complete(artifacts, base=None, requested=()):
    reports = {".md", ".hwpx", ".docx", ".pptx", ".pdf", *requested}
    return any(Path(item["path"]).suffix.lower() in reports
               and (valid_output(Path(base) / item["path"]) if base is not None
                    else item.get("sha256") != hashlib.sha256(b"").hexdigest())
               for item in artifacts)
