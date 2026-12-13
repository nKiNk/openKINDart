from __future__ import annotations

import io
import re
import zipfile
from dataclasses import dataclass, field


def _norm(name: str) -> str:
    return name.rsplit("/", 1)[-1].lower()


def find_contents_entry(zf: zipfile.ZipFile) -> str | None:
    names = zf.namelist()
    exact = [n for n in names if _norm(n) == "contents.xml"]
    if exact:
        return exact[0]
    cand = [n for n in names if re.match(r"contents.*\.xml$", _norm(n))]
    if not cand:
        cand = [n for n in names if _norm(n).endswith(".xml") and _norm(n) != "meta.xml"]
    if not cand:
        return None
    return max(cand, key=lambda n: zf.getinfo(n).file_size)


def detect_encoding(raw: bytes) -> str:
    head = raw[:200].decode("ascii", "ignore").lower()
    m = re.search(r'encoding=["\']([\w-]+)["\']', head)
    if m:
        enc = m.group(1).lower()
        return {
            "euc-kr": "euc-kr",
            "ks_c_5601-1987": "euc-kr",
            "cp949": "cp949",
            "utf-8": "utf-8",
            "utf8": "utf-8",
        }.get(enc, enc)
    try:
        raw.decode("utf-8")
        return "utf-8"
    except UnicodeDecodeError:
        return "euc-kr"


def _recover_name(name: str) -> str:
    for src in ("cp437", "latin-1"):
        try:
            b = name.encode(src)
        except (UnicodeEncodeError, LookupError):
            continue
        for dst in ("euc-kr", "cp949"):
            try:
                return b.decode(dst)
            except (UnicodeDecodeError, LookupError):
                continue
    return name


@dataclass
class DsdDocument:

    path: str
    contents_entry: str
    encoding: str
    xml_text: str
    image_map: dict[str, str] = field(default_factory=dict)
    raw_zip: bytes | None = None

    def _open_zip(self) -> zipfile.ZipFile:
        if self.raw_zip is not None:
            return zipfile.ZipFile(io.BytesIO(self.raw_zip), "r")
        return zipfile.ZipFile(self.path, "r")

    def read_image(self, recovered_name: str) -> tuple[bytes, str] | None:
        entry = self.image_map.get(recovered_name)
        if entry is None:
            base = recovered_name.rsplit("/", 1)[-1].lower()
            for rec, ent in self.image_map.items():
                if rec.rsplit("/", 1)[-1].lower() == base:
                    entry = ent
                    break
        if entry is None:
            return None
        with self._open_zip() as zf:
            data = zf.read(entry)
        ext = entry.rsplit(".", 1)[-1].lower() if "." in entry else ""
        ctype = {
            "jpg": "image/jpeg",
            "jpeg": "image/jpeg",
            "png": "image/png",
            "gif": "image/gif",
            "bmp": "image/bmp",
            "tif": "image/tiff",
            "tiff": "image/tiff",
        }.get(ext, "application/octet-stream")
        return data, ctype


def _from_zip(zf: zipfile.ZipFile, path: str, raw_zip: bytes | None) -> DsdDocument:
    entry = find_contents_entry(zf)
    if not entry:
        raise ValueError("본문 contents.xml을 찾을 수 없습니다.")
    raw = zf.read(entry)
    image_map: dict[str, str] = {}
    for name in zf.namelist():
        if name == entry:
            continue
        low = name.lower()
        if low.endswith((".jpg", ".jpeg", ".png", ".gif", ".bmp", ".tif", ".tiff")):
            image_map[_recover_name(name)] = name
    enc = detect_encoding(raw)
    text = raw.decode(enc, "replace")
    return DsdDocument(
        path=path,
        contents_entry=entry,
        encoding=enc,
        xml_text=text,
        image_map=image_map,
        raw_zip=raw_zip,
    )


def load(path: str) -> DsdDocument:
    with zipfile.ZipFile(path, "r") as zf:
        return _from_zip(zf, path, raw_zip=None)


def load_bytes(data: bytes, name: str = "upload.dsd") -> DsdDocument:
    with zipfile.ZipFile(io.BytesIO(data), "r") as zf:
        return _from_zip(zf, name, raw_zip=data)
