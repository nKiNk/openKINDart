from __future__ import annotations

import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path

LINK = "{http://www.xbrl.org/2003/linkbase}"
XLINK = "{http://www.w3.org/1999/xlink}"
XML_LANG = "{http://www.w3.org/XML/1998/namespace}lang"

DEFAULT_TAXONOMY_DIR = (Path(__file__).resolve().parents[2]
                        / "data" / "taxonomy" / "dart-2026-01-31")


@dataclass(frozen=True)
class ElementLabel:
    element_id: str
    label: str
    lang: str
    role: str

    @property
    def qname(self) -> str:
        prefix, _, name = self.element_id.partition("_")
        return f"{prefix}:{name}"


def _parse_label_linkbase(path: Path) -> list[ElementLabel]:
    locs: dict[str, str] = {}
    labels: dict[str, list[tuple[str, str, str]]] = {}
    arcs: list[tuple[str, str]] = []

    for _, el in ET.iterparse(path, events=("end",)):
        tag = el.tag
        if tag == f"{LINK}loc":
            href = el.get(f"{XLINK}href", "")
            frag = href.rsplit("#", 1)[-1]
            locs[el.get(f"{XLINK}label", "")] = frag
        elif tag == f"{LINK}label":
            key = el.get(f"{XLINK}label", "")
            labels.setdefault(key, []).append((
                (el.text or "").strip(),
                el.get(XML_LANG, ""),
                el.get(f"{XLINK}role", "").rsplit("/", 1)[-1],
            ))
        elif tag == f"{LINK}labelArc":
            arcs.append((el.get(f"{XLINK}from", ""), el.get(f"{XLINK}to", "")))
        if tag.startswith(LINK):
            el.clear()

    out: list[ElementLabel] = []
    for from_key, to_key in arcs:
        element_id = locs.get(from_key)
        if not element_id:
            continue
        for text, lang, role in labels.get(to_key, []):
            if text:
                out.append(ElementLabel(element_id, text, lang, role))
    return out


def declared_names(taxonomy_dir: str | Path = DEFAULT_TAXONOMY_DIR) -> set[str]:
    import re

    taxonomy_dir = Path(taxonomy_dir)
    xsd_files = sorted(taxonomy_dir.glob("*.xsd"))
    if not xsd_files:
        raise FileNotFoundError(
            f"{taxonomy_dir} 에 택소노미 XSD 가 없습니다 — README 의 다운로드 절차 참고")
    names: set[str] = set()
    pattern = re.compile(r'<(?:\w+:)?element\s[^>]*?name="([^"]+)"')
    for path in xsd_files:
        names.update(pattern.findall(path.read_text(encoding="utf-8", errors="replace")))
    return names


def search_elements(query: str, taxonomy_dir: str | Path = DEFAULT_TAXONOMY_DIR,
                    limit: int = 30) -> list[ElementLabel]:
    taxonomy_dir = Path(taxonomy_dir)
    lab_files = sorted(taxonomy_dir.glob("*lab_*.xml"))
    if not lab_files:
        raise FileNotFoundError(
            f"{taxonomy_dir} 에 레이블 파일(lab_*.xml)이 없습니다 — README 의 택소노미 다운로드 절차 참고")
    q = query.lower()
    results: list[ElementLabel] = []
    seen: set[tuple[str, str]] = set()
    for path in lab_files:
        for item in _parse_label_linkbase(path):
            if q in item.label.lower() or q in item.element_id.lower():
                key = (item.element_id, item.label)
                if key in seen:
                    continue
                seen.add(key)
                results.append(item)
                if len(results) >= limit:
                    return results
    return results
