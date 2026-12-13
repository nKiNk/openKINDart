from __future__ import annotations

import fnmatch
import os
import re
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

NL = "\r\n"
_TOK = re.compile(r"<(/?)([A-Za-z][A-Za-z0-9-]*)\b([^>]*?)(/?)>")
KEEP = {"BODY", "COVER", "TOC", "SECTION-1", "SECTION-2", "SECTION-3", "LIBRARY", "INSERTION", "APPENDIX",
        "WARNING", "TABLE-GROUP", "TITLE", "IMAGE", "P", "TABLE", "PGBRK", "COVER-TITLE", "SUMMARY",
        "COMPANY-NAME", "DOCUMENT-HEADER", "FORMULA-VERSION", "DOCUMENT-NAME"}
CONTAINERS = {"BODY", "COVER", "TOC", "SECTION-1", "SECTION-2", "SECTION-3", "LIBRARY", "INSERTION"}


@dataclass
class Node:
    tag: str
    attrs: str
    start: int
    open_end: int
    close_start: int = -1
    end: int = -1
    parent: "Node | None" = None
    children: list = field(default_factory=list)

    def inner(self, t: str) -> str:
        return t[self.open_end:self.close_start]

    def whole(self, t: str) -> str:
        return t[self.start:self.end]

    def attr(self, name: str) -> str:
        m = re.search(rf'\b{name}="([^"]*)"', self.attrs)
        return m.group(1) if m else ""


def parse(t: str) -> Node:
    root = Node("#ROOT", "", 0, 0)
    stack = [root]
    for m in _TOK.finditer(t):
        close, tag, attrs, selfc = m.group(1), m.group(2).upper(), m.group(3), m.group(4)
        if tag not in KEEP:
            continue
        if not close:
            n = Node(tag, attrs, m.start(), m.end(), parent=stack[-1])
            stack[-1].children.append(n)
            if selfc:
                n.close_start = n.end = m.end()
            else:
                stack.append(n)
        else:
            for i in range(len(stack) - 1, 0, -1):
                if stack[i].tag == tag:
                    for k in range(len(stack) - 1, i - 1, -1):
                        stack[k].close_start = m.start() if k == i else stack[k].close_start
                        stack[k].end = m.end() if k == i else (stack[k].end if stack[k].end >= 0 else m.start())
                    del stack[i:]
                    break
    root.close_start = root.end = len(t)
    return root


def walk(n: Node):
    for c in n.children:
        yield c
        yield from walk(c)


def plain(s: str) -> str:
    return re.sub(r"\s+", "", re.sub(r"<[^>]+>", "", s or ""))


def title_of(n: Node, t: str) -> str:
    for c in n.children:
        if c.tag == "TITLE":
            return plain(c.inner(t))
    return ""


def path_of(n: Node, t: str) -> tuple:
    out = []
    p = n.parent if n.tag not in ("SECTION-1", "SECTION-2", "SECTION-3") else n
    while p is not None:
        if p.tag in ("SECTION-1", "SECTION-2", "SECTION-3"):
            out.append(title_of(p, t))
        elif p.tag in ("COVER", "TOC"):
            out.append("#" + p.tag)
        p = p.parent
    return tuple(reversed(out))


def container_of(n: Node) -> Node:
    p = n.parent
    while p is not None and p.tag in ("LIBRARY", "INSERTION"):
        p = p.parent
    return p


def landmark(n: Node, t: str):
    if n.tag == "TITLE":
        return ("TITLE", plain(n.inner(t))[:40])
    if n.tag == "TABLE-GROUP":
        return ("TG", n.attr("ACLASS").split(":")[0])
    if n.tag in ("SECTION-1", "SECTION-2", "SECTION-3"):
        return ("SEC", title_of(n, t)[:40])
    if n.tag in ("COVER", "TOC"):
        return (n.tag,)
    return None


def unit_forms(form_dirs: list[str]) -> list[dict]:
    out = []
    for d in form_dirs:
        if not os.path.isdir(d):
            continue
        for f in sorted(os.listdir(d)):
            if not re.search(r"\.dslx?$", f):
                continue
            key = re.sub(r"@\d+_\d+", "", f)
            stem = f.split("#", 1)[1].rsplit(".", 1)[0] if "#" in f else f
            try:
                with open(os.path.join(d, f), "rb") as fh:
                    raw = fh.read().decode("utf-8", "replace")
            except OSError:
                raw = ""
            out.append({"file": f, "key": key, "stem": stem, "ext": f.rsplit(".", 1)[1], "path": os.path.join(d, f),
                        "aclass": set(a.split(":")[0] for a in re.findall(r'<TABLE-GROUP\b[^>]*ACLASS="([^"]+)"', raw)),
                        "titles": set(plain(x)[:30] for x in re.findall(r"<TITLE\b[^>]*>(.*?)</TITLE>", raw, re.S)) - {""}})
    return out


def lib_signature(lib: Node, t: str) -> dict:
    inner = lib.inner(t)
    return {"aclass": set(a.split(":")[0] for a in re.findall(r'<TABLE-GROUP\b[^>]*ACLASS="([^"]+)"', inner)),
            "titles": set(plain(x)[:30] for x in re.findall(r"<TITLE\b[^>]*>(.*?)</TITLE>", inner, re.S)) - {""}}


def insertion_list(ins: Node, t: str) -> str:
    m = re.search(r"<LIBRARYLIST>(.*?)</LIBRARYLIST>", ins.inner(t), re.S)
    return m.group(1).strip() if m else ""


def candidates(ins: Node, t: str, units: list[dict]) -> list[dict]:
    pats = [p.strip() for p in insertion_list(ins, t).split("|") if p.strip()]
    return [u for u in units if any(fnmatch.fnmatch(u["key"], p) for p in pats)]


def map_libraries(pub: str, proot: Node, form: str, froot: Node, units: list[dict]):
    slots = [n for n in walk(froot) if n.tag == "INSERTION" and not any(a.tag == "INSERTION" for a in _ancestors(n))]
    libs = [n for n in walk(proot) if n.tag == "LIBRARY" and not any(a.tag == "LIBRARY" for a in _ancestors(n))]
    used, out = set(), []
    for lib in libs:
        sig = lib_signature(lib, pub)
        lp = path_of(lib, pub)
        best = None
        for i, s in enumerate(slots):
            if i in used:
                continue
            same = path_of(s, form) == lp
            for u in candidates(s, form, units):
                score = 3 * len(sig["aclass"] & u["aclass"]) + 2 * len(sig["titles"] & u["titles"]) + (1 if same else 0)
                if not (sig["aclass"] & u["aclass"]) and not (sig["titles"] & u["titles"]):
                    score = 0.5 if same else 0
                if score and (best is None or score > best[0] or (score == best[0] and same and not best[3])):
                    best = (score, i, u, same)
        if best:
            used.add(best[1])
            out.append((lib, slots[best[1]], best[2]))
        else:
            out.append((lib, None, None))
    return out, slots, used


def _ancestors(n: Node):
    p = n.parent
    while p is not None:
        yield p
        p = p.parent


def wrap_library(lib_inner: str, unit: dict | None) -> str:
    fn = ""
    if unit:
        fn = f'<FILENAME ATYPE="{unit["ext"]}">{unit["stem"]}</FILENAME>{NL}'
    return f"<LIBRARY>{NL}{fn}{lib_inner.strip()}{NL}</LIBRARY>"


def insertion_with(slot_text: str, lib_block: str) -> str:
    i = slot_text.rfind("</INSERTION>")
    return slot_text[:i] + lib_block + NL + slot_text[i:]


def apply_edits(t: str, edits: list) -> str:
    norm = [(e[0], e[1], e[2], e[3] if len(e) > 3 else i) for i, e in enumerate(edits)]
    spans = sorted([x for x in norm if x[0] != x[1]], key=lambda x: x[0])
    for a, b in zip(spans, spans[1:]):
        if b[0] < a[1]:
            raise ValueError(f"겹치는 구간 편집 {a[:2]} {b[:2]}")
    for s, e, new, _ in sorted(norm, key=lambda x: (x[0], x[1], x[3]), reverse=True):
        t = t[:s] + new + t[e:]
    return t


def strip_default_lib(slot_text: str) -> str:
    r = parse(slot_text)
    libs = [n for n in walk(r) if n.tag == "LIBRARY" and not any(a.tag == "LIBRARY" for a in _ancestors(n))]
    for n in sorted(libs, key=lambda x: x.start, reverse=True):
        e = n.end
        while e < len(slot_text) and slot_text[e] in "\r\n":
            e += 1
        slot_text = slot_text[:n.start] + slot_text[e:]
    return slot_text


def slot_shell_open(slot_text: str) -> str:
    st = strip_default_lib(slot_text)
    return st[:st.rfind("</INSERTION>")]


def anchor_in(other: str, oroot: Node, path: tuple, lm, after_slot: dict) -> int | None:
    for n in walk(oroot):
        if lm is None:
            continue
        if lm[0] == "SLOT":
            continue
        if landmark(n, other) != lm:
            continue
        own = path_of(n, other)
        if lm[0] in ("COVER", "TOC") or (lm[0] == "SEC" and own[:-1] == path) or (lm[0] != "SEC" and own == path):
            return n.end
    return None


def prev_landmark(n: Node, t: str, slot_ids: dict):
    cont = container_of(n)
    seq = []
    for c in walk(cont):
        if container_of(c) is not cont and c is not cont:
            if c.tag not in ("SECTION-1", "SECTION-2", "SECTION-3"):
                continue
        if c.start >= n.start:
            break
        if c.tag in ("TITLE", "TABLE-GROUP") and container_of(c) is cont and not any(a.tag == "TABLE-GROUP" for a in _ancestors(c)):
            seq.append(landmark(c, t))
        elif c.tag in ("SECTION-1", "SECTION-2", "SECTION-3") and c.parent is not None and container_of(c) is cont:
            seq.append(landmark(c, t))
        elif c.tag in ("INSERTION", "APPENDIX", "WARNING") and id(c) in slot_ids and container_of(c) is cont:
            seq.append(("SLOT", slot_ids[id(c)]))
        elif c.tag in ("COVER", "TOC") and cont.tag == "BODY":
            seq.append(landmark(c, t))
    return seq[-1] if seq else None


def _path_text(path: tuple) -> str:
    return " > ".join(x for x in path if x)


def _sig(s: str) -> str:
    import hashlib
    return hashlib.sha1(plain(s).encode("utf-8")).hexdigest()[:16]


def slot_label(slot: Node, t: str) -> str:
    inner = slot.inner(t)
    m = re.search(r"『([^』]+)』", inner)
    if m:
        return plain(m.group(1))[:60]
    lst = insertion_list(slot, t)
    first = lst.split("|")[0].strip() if lst else ""
    return re.sub(r"^.*#\*?|\*?\.dslx?$", "", first)[:60]


def build_B(pub: str, form: str, units: list[dict]) -> tuple[str, dict]:
    proot, froot = parse(pub), parse(form)
    pairs, slots, used = map_libraries(pub, proot, form, froot, units)
    edits, info = [], {"wrapped": 0, "unwrapped_libs": 0, "slots_added": 0, "slots_skipped": 0}
    seq = [0]
    def ins(pos, text):
        seq[0] += 1
        edits.append((pos, pos, text, seq[0]))
    fslots = [n for n in walk(froot) if n.tag in ("INSERTION", "APPENDIX", "WARNING")
              and not any(a.tag in ("INSERTION", "APPENDIX") for a in _ancestors(n))]
    ids = {id(n): i for i, n in enumerate(fslots)}
    placed = {}
    for lib, slot, unit in pairs:
        if slot is None:
            info["unwrapped_libs"] += 1
            continue
        ins(lib.start, slot_shell_open(slot.whole(form)))
        if unit and "<FILENAME" not in pub[lib.open_end:lib.open_end + 200]:
            ins(lib.open_end, NL + f'<FILENAME ATYPE="{unit["ext"]}">{unit["stem"]}</FILENAME>')
        ins(lib.end, NL + "</INSERTION>")
        placed[ids[id(slot)]] = lib.end
        info["wrapped"] += 1
    body = next((n for n in walk(proot) if n.tag == "BODY"), None)
    tocm = re.search(r'<TITLE ATOC="N"[^>]*>\s*목\s*차\s*</TITLE>\s*(?:<P></P>\s*)?(?:<PGBRK></PGBRK>)?', pub)
    for i, fs in enumerate(fslots):
        if i in placed:
            continue
        lm = prev_landmark(fs, form, ids)
        path = path_of(fs, form)
        pos = None
        if lm is None:
            cont = container_of(fs)
            if cont.tag == "BODY":
                pos = body.open_end if body else None
            else:
                for n in walk(proot):
                    if n.tag == cont.tag and path_of(n, pub) == path_of(cont, form):
                        t0 = next((c for c in n.children if c.tag == "TITLE"), None)
                        pos = t0.end if t0 else n.open_end
                        break
        elif lm[0] == "SLOT":
            pos = placed.get(lm[1])
        elif lm == ("TOC",):
            pos = tocm.end() if tocm else None
        else:
            pos = anchor_in(pub, proot, path, lm, placed)
        if pos is None:
            info["slots_skipped"] += 1
            continue
        placed[i] = pos
        ins(pos, NL + strip_default_lib(fs.whole(form)))
        info["slots_added"] += 1
    if tocm and "<TOC>" not in pub:
        seq[0] += 1
        edits.append((tocm.start(), tocm.end(), f"<TOC>{NL}{tocm.group(0)}{NL}</TOC>", seq[0]))
        info["toc"] = 1
    return apply_edits(pub, edits), info


def build_A(pub: str, form: str, units: list[dict]) -> tuple[str, dict]:
    proot, froot = parse(pub), parse(form)
    pairs, slots, used = map_libraries(pub, proot, form, froot, units)
    edits, info = [], {"libraries_into_slots": 0, "table_groups": 0, "free_blocks": 0, "free_unplaced": 0}
    parts: list[dict] = []
    for tag in ("COMPANY-NAME", "SUMMARY"):
        fp = next((n for n in walk(froot) if n.tag == tag), None)
        pp = next((n for n in walk(proot) if n.tag == tag), None)
        if fp and pp:
            edits.append((fp.start, fp.end, pp.whole(pub)))
    fc = next((n for n in walk(froot) if n.tag == "COVER"), None)
    pc = next((n for n in walk(proot) if n.tag == "COVER"), None)
    if fc and pc:
        edits.append((fc.start, fc.end, pc.whole(pub)))
    slot_end = {}
    filled = set()
    for lib, slot, unit in pairs:
        if slot is None:
            info["unplaced_libs"] = info.get("unplaced_libs", 0) + 1
            continue
        edits.append((slot.start, slot.end, insertion_with(strip_default_lib(slot.whole(form)), wrap_library(lib.inner(pub), unit))))
        slot_end[id(lib)] = slot.end
        filled.add(id(slot))
        info["libraries_into_slots"] += 1
    for s0 in slots:
        if id(s0) in filled or any(a.tag == "COVER" for a in _ancestors(s0)):
            continue
        parts.append({"kind": "slot", "path": _path_text(path_of(s0, form)), "title": slot_label(s0, form)})
        if re.search(r"<LIBRARY[\s>]", s0.inner(form)):
            edits.append((s0.start, s0.end, strip_default_lib(s0.whole(form))))
            info["defaults_removed"] = info.get("defaults_removed", 0) + 1
    pgroups = {}
    for n in walk(proot):
        if n.tag == "TABLE-GROUP" and not any(a.tag in ("LIBRARY", "COVER") for a in _ancestors(n)):
            pgroups.setdefault((path_of(n, pub), n.attr("ACLASS").split(":")[0]), []).append(n)
    for n in walk(froot):
        if n.tag == "TABLE-GROUP" and not any(a.tag in ("INSERTION", "COVER") for a in _ancestors(n)):
            key = (path_of(n, form), n.attr("ACLASS").split(":")[0])
            if pgroups.get(key):
                src = pgroups[key].pop(0)
                edits.append((n.start, n.end, src.whole(pub)))
                info["table_groups"] += 1
            elif not any(a.tag == "LIBRARY" for a in _ancestors(n)):
                parts.append({"kind": "table", "path": _path_text(key[0]), "title": key[1],
                              "aclass": key[1], "sig": _sig(n.whole(form))})
    fsec = {}
    for n in walk(froot):
        if n.tag in ("SECTION-1", "SECTION-2", "SECTION-3"):
            fsec.setdefault(path_of(n, form), n)
    moved = set()
    pub_paths = {path_of(n, pub) for n in walk(proot)
                 if n.tag in ("SECTION-1", "SECTION-2", "SECTION-3") and not any(a.tag == "LIBRARY" for a in _ancestors(n))}
    for fp, fn in fsec.items():
        if fp not in pub_paths and fp[:-1] in pub_paths | {()} and not any(a.tag in ("LIBRARY", "INSERTION") for a in _ancestors(fn)):
            parts.append({"kind": "section", "path": _path_text(fp), "title": fp[-1] if fp else "",
                          "sig": _sig(fn.whole(form))})
    for n in walk(proot):
        if n.tag not in ("SECTION-1", "SECTION-2", "SECTION-3") or any(a.tag == "LIBRARY" for a in _ancestors(n)):
            continue
        p = path_of(n, pub)
        target = fsec.get(p)
        if target is None:
            if any(id(a) in moved for a in _ancestors(n)):
                continue
            parent = fsec.get(p[:-1])
            if parent is None and len(p) == 1:
                parent = next((b for b in walk(froot) if b.tag == "BODY"), None)
            if parent is not None:
                edits.append((parent.close_start, parent.close_start, n.whole(pub) + NL))
                moved.add(id(n))
                parts.append({"kind": "old_section", "path": _path_text(p), "title": p[-1] if p else ""})
                info["sections_appended"] = info.get("sections_appended", 0) + 1
            else:
                info["sections_unmatched"] = info.get("sections_unmatched", 0) + 1
            continue
        for s0, e0, _ in _free_blocks(target, form, keep_empty=True):
            edits.append((s0, e0, ""))
            info["form_free_removed"] = info.get("form_free_removed", 0) + 1
        free = _free_blocks(n, pub, keep_empty=True)
        if not free:
            continue
        for s, e, lm in free:
            pos = None
            if lm is not None:
                if lm[0] == "LIB":
                    pos = slot_end.get(lm[1])
                else:
                    for c in target.children:
                        if landmark(c, form) == lm:
                            pos = c.end
                            break
            if pos is None:
                t0 = next((c for c in target.children if c.tag == "TITLE"), None)
                pos = t0.end if t0 else target.open_end
                info["free_unplaced"] += 0 if lm is None else 1
            edits.append((pos, pos, NL + pub[s:e]))
            info["free_blocks"] += 1
    out = apply_edits(form, edits)
    info["new_parts"] = parts
    return out, info


def _free_blocks(sec: Node, t: str, keep_empty: bool = False):
    out = []
    prev = None
    cur_start = None
    pos = sec.open_end
    kids = sorted(sec.children, key=lambda c: c.start)
    run = []
    def flush():
        if run:
            out.append((run[0].start, run[-1].end, prev_key[0]))
            run.clear()
    prev_key = [None]
    for c in kids:
        if c.tag in ("P", "TABLE", "PGBRK", "IMAGE"):
            if not run:
                prev_key[0] = prev
            run.append(c)
            continue
        flush()
        if c.tag == "TITLE":
            prev = ("TITLE", plain(c.inner(t))[:40])
        elif c.tag == "TABLE-GROUP":
            prev = ("TG", c.attr("ACLASS").split(":")[0])
        elif c.tag in ("SECTION-1", "SECTION-2", "SECTION-3"):
            prev = ("SEC", title_of(c, t)[:40])
        elif c.tag == "LIBRARY":
            prev = ("LIB", id(c))
    flush()
    if keep_empty:
        return out
    return [(s, e, k) for s, e, k in out if plain(t[s:e]) or "<TABLE" in t[s:e] or "<PGBRK" in t[s:e]]


def _ver_key(v: str) -> tuple:
    try:
        return tuple(int(x) for x in (v or "").split("."))
    except ValueError:
        return ()


def drop_missing_images(t: str, have: set[str]) -> tuple[str, int]:
    gone = [0]

    def keep(m):
        names = re.findall(r"<IMG\b[^>]*>([^<]*)</IMG>", m.group(0))
        if names and all(Path(n.strip()).name in have for n in names):
            return m.group(0)
        gone[0] += 1
        return ""
    return re.sub(r"<IMAGE\b.*?</IMAGE>\s*", keep, t, flags=re.S), gone[0]


_UNIT = re.compile(r"<(P|TD|TE|TU|TH|TITLE)\b[^>]*>(.*?)</\1>", re.S)


def text_units(t: str) -> Counter:
    out = Counter()
    for m in _UNIT.finditer(t):
        x = plain(m.group(2))
        if x:
            out[x] += 1
    return out


def _toc_region(t: str) -> str:
    m = re.search(r'<TITLE ATOC="N"[^>]*>\s*목\s*차\s*</TITLE>', t)
    if not m:
        return ""
    end = t.find("<SECTION-1", m.end())
    return t[m.start(): end if end > 0 else m.end()]


def form_text(code: str, fetch: bool = True) -> tuple[str, str] | None:
    from core.codec import dsd_meta
    from core.forms import store
    got = store.load_dst(code)
    if not got and fetch:
        try:
            if store.fetch_dart(code).get("ok"):
                got = store.load_dst(code)
        except Exception:
            got = None
    if not got:
        return None
    raw, ver = got
    return dsd_meta.normalize_from_opendart(raw).decode("utf-8", "replace"), ver


def unit_dirs(form: str) -> list[str]:
    from core.forms import store
    codes = set(re.findall(r"(\d{5})(?=[_#@])", " ".join(re.findall(r"<LIBRARYLIST>(.*?)</LIBRARYLIST>", form, re.S))))
    base = store._dir("dart")
    return [str(base / store._MEMBER_OF.get(c, c)) for c in sorted(codes)]


def port(pub: str, image_names: set[str] | None = None, form: tuple[str, str] | None = None,
         units: list[dict] | None = None) -> tuple[str, dict]:
    from core.codec import dsd_meta
    from core.forms import version as fv
    info: dict = {"mode": "", "new_parts": []}
    pub, info["images_dropped"] = drop_missing_images(pub, set(image_names or ()))
    code_m = re.search(r'<DOCUMENT-NAME\b[^>]*ACODE="(\d+)"', pub)
    if not code_m:
        info["fallback"] = "문서 코드 없음"
        return pub, info
    if form is None:
        try:
            form = form_text(code_m.group(1))
        except Exception as e:
            form = None
            info["fallback"] = f"서식 읽기 실패: {e}"
    if not form:
        info.setdefault("fallback", "서식 없음")
        return pub, info
    ftext = form[0]
    dv, fvv = fv.doc_version(pub)["version"], fv.doc_version(ftext)["version"]
    info["from"], info["to"] = dv, fvv
    if units is None:
        units = unit_forms(unit_dirs(ftext))
    mode = "B" if (dv and dv == fvv) or (_ver_key(dv) > _ver_key(fvv)) else "A"
    try:
        out, detail = (build_B if mode == "B" else build_A)(pub, ftext, units)
    except Exception as e:
        info["fallback"] = f"{mode} 변환 실패: {e}"
        return pub, info
    out = recount_all(out)
    out = out.replace("\r\n", "\n").replace("\n", "\r\n")
    out, _ = dsd_meta.fix_xml_text(out)
    why = dsd_meta.xml_problem(out)
    if not why:
        try:
            from core.codec import dsd_editor_checks as ec
            probs = ec.problems(out)
            why = probs[0]["message"] if probs else ""
        except Exception:
            why = ""
    if not why:
        need = text_units(pub)
        if mode == "A":
            need -= text_units(_toc_region(pub))
        lost = need - text_units(out)
        if lost:
            why = f"원문 글 {sum(lost.values())}곳 누락"
    if why:
        info["fallback"] = f"{mode}: {why}"
        return pub, info
    info["mode"] = mode
    info["new_parts"] = detail.get("new_parts", []) if mode == "A" else []
    info["detail"] = {k: v for k, v in detail.items() if k != "new_parts"}
    return out, info


def part_status(t: str, parts: list[dict]) -> list[dict]:
    root = parse(t)
    secs = {}
    groups: dict = {}
    for n in walk(root):
        if n.tag in ("SECTION-1", "SECTION-2", "SECTION-3"):
            secs.setdefault(_path_text(path_of(n, t)), n)
        elif n.tag == "TABLE-GROUP":
            groups.setdefault((_path_text(path_of(n, t)), n.attr("ACLASS").split(":")[0]), []).append(n)
    out = []
    for p in parts:
        q = {k: v for k, v in p.items() if k not in ("sig", "aclass")}
        if p.get("kind") == "section":
            n = secs.get(p["path"])
            q["filled"] = n is None or _sig(n.whole(t)) != p.get("sig")
        elif p.get("kind") == "table":
            ns = groups.get((p["path"], p.get("aclass", "")), [])
            q["filled"] = not ns or any(_sig(n.whole(t)) != p.get("sig") for n in ns)
        elif p.get("kind") == "slot":
            q["filled"] = any(n.tag == "INSERTION" and _path_text(path_of(n, t)) == p["path"]
                              and slot_label(n, t) == p.get("title") and re.search(r"<LIBRARY[\s>]", n.inner(t))
                              for n in walk(root))
        else:
            q["filled"] = True
        out.append(q)
    return out


def slot_list(t: str, units: list[dict] | None = None) -> list[dict]:
    if units is None:
        units = unit_forms(unit_dirs(t))
    out = []
    for i, n in enumerate(slot_nodes(t)):
        inside = [unit_stem(x, t) for x in slot_units(n, t)]
        out.append({"slot": i, "path": _path_text(path_of(n, t)), "title": slot_label(n, t),
                    "filled": bool(inside), "inside": inside, "multi": n.attr("ADUPLICATION") == "Y",
                    "units": [u["file"] for u in candidates(n, t, units)][:12]})
    return out


class SlotFull(ValueError):
    pass


_FREQ_RE = re.compile(r'(\bAFREQUENCY=")[^"]*(")')


def slot_nodes(t: str) -> list[Node]:
    return [x for x in walk(parse(t)) if x.tag == "INSERTION"]


def slot_units(n: Node, t: str) -> list[Node]:
    return [c for c in n.children if c.tag == "LIBRARY"]


def unit_stem(lib: Node, t: str) -> str:
    m = re.match(r"\s*<FILENAME\b[^>]*>([^<]*)</FILENAME>", lib.inner(t))
    return m.group(1).strip() if m else ""


def _recount(t: str, n: Node) -> str:
    head = t[n.start:n.open_end]
    return t[:n.start] + _FREQ_RE.sub(lambda m: m.group(1) + str(len(slot_units(n, t))) + m.group(2), head, count=1) + t[n.open_end:]


def recount_all(t: str) -> str:
    for n in sorted(slot_nodes(t), key=lambda x: x.start, reverse=True):
        t = _recount(t, n)
    return t


def library_inner(dsl_text: str) -> str:
    m = re.search(r"<LIBRARY\b[^>]*>(.*)</LIBRARY>", dsl_text, re.S)
    if not m:
        raise ValueError("단위서식에 LIBRARY 가 없음")
    return re.sub(r"<FILENAME\b[^>]*>.*?</FILENAME>\s*", "", m.group(1), flags=re.S)


def unit_name(file_name: str) -> dict:
    base = Path(file_name).name
    stem, _, ext = base.rpartition(".")
    return {"stem": stem.split("#", 1)[1] if "#" in stem else stem, "ext": ext or "dsl"}


def insert_into_slot(t: str, slot: int, body: str, file_name: str = "") -> str:
    nodes = slot_nodes(t)
    if not (0 <= slot < len(nodes)):
        raise ValueError(f"슬롯 {slot} 없음(전체 {len(nodes)}개)")
    n = nodes[slot]
    if not insertion_list(n, t):
        raise ValueError(f"슬롯 {slot} 은 단위서식 자리가 아님(안내 글)")
    if slot_units(n, t) and n.attr("ADUPLICATION") != "Y":
        raise SlotFull(f"슬롯 {slot} 은 한 벌만 받는다(이미 든 것: {unit_stem(slot_units(n, t)[0], t)})")
    block = insertion_with(n.whole(t), wrap_library(body.replace("\r\n", "\n").replace("\n", NL),
                                                    unit_name(file_name) if file_name else None))
    if "\r\n" not in t:
        block = block.replace("\r\n", "\n")
    t = t[:n.start] + block + t[n.end:]
    return _recount(t, slot_nodes(t)[slot])


def remove_from_slot(t: str, slot: int, k: int) -> str:
    nodes = slot_nodes(t)
    if not (0 <= slot < len(nodes)):
        raise ValueError(f"슬롯 {slot} 없음(전체 {len(nodes)}개)")
    libs = slot_units(nodes[slot], t)
    if not (0 <= k < len(libs)):
        raise ValueError(f"슬롯 {slot} 에 단위서식 {k} 없음(든 것 {len(libs)}개)")
    lib = libs[k]
    e = lib.end
    while e < len(t) and t[e] in "\r\n":
        e += 1
    t = t[:lib.start] + t[e:]
    return _recount(t, slot_nodes(t)[slot])


def fill_slot(t: str, slot: int, unit: str, units: list[dict] | None = None) -> str:
    nodes = slot_nodes(t)
    if not (0 <= slot < len(nodes)):
        raise ValueError(f"슬롯 {slot} 없음(전체 {len(nodes)}개)")
    if units is None:
        units = unit_forms(unit_dirs(t))
    cands = candidates(nodes[slot], t, units)
    want = (unit or "").strip()
    pick = next((u for u in cands if want in (u["file"], u["stem"])), None) \
        or next((u for u in cands if want and want in u["file"]), None)
    if pick is None:
        raise ValueError(f"슬롯 {slot} 에 맞는 단위서식이 아님: {want} (가능: {', '.join(u['file'] for u in cands[:6]) or '없음'})")
    raw = Path(pick["path"]).read_bytes().decode("utf-8", "replace")
    return insert_into_slot(t, slot, library_inner(raw), pick["file"])
