"""Build public pages locally with uv run docs/build_site.py."""
# /// script
# requires-python = ">=3.11"
# dependencies = ["markdown-it-py==4.0.0"]
# ///
from html import escape
import json
from pathlib import Path
import re
import shutil
from urllib.parse import urljoin

from markdown_it import MarkdownIt

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "build/site"
BASE = "https://nkink.github.io/openKINDart/"
REPO = "https://github.com/nKiNk/openKINDart"
md = MarkdownIt("commonmark").enable("table")
PAGES = {
    "README.md": "index",
    "README.en.md": "en",
    "docs/USER_GUIDE.md": "guide",
    "docs/EXAMPLES.md": "examples",
    "docs/FAQ.md": "faq",
    "docs/DART_OPEN_SOURCE.md": "dart-open-source",
    "docs/REUSE.md": "reuse",
    "THIRD_PARTY_NOTICES.md": "sources",
    "docs/SUPPORT.md": "support",
}
NAV = {"index": "KINDart", "guide": "사용 가이드", "examples": "업무별 사례",
       "dart-open-source": "도구 비교", "reuse": "반복 조사 실험",
       "faq": "FAQ", "support": "지원 범위", "sources": "출처", "en": "English"}


def target(source, href):
    if href.startswith(("https:", "http:", "#", "mailto:")):
        return href
    name, _, anchor = href.partition("#")
    path = (ROOT / source).parent.joinpath(name).resolve().relative_to(ROOT).as_posix()
    if path == "docs/EXAMPLES.md" and anchor:
        return anchor + ".html"
    if path in PAGES:
        return html_path(PAGES[path]) + ("#" + anchor if anchor else "")
    if path.startswith("docs/images/"):
        return path.removeprefix("docs/")
    kind = "tree" if (ROOT / path).is_dir() else "blob"
    return f"{REPO}/{kind}/main/{path}" + ("#" + anchor if anchor else "")


def render(source, text):
    tokens = md.parse(text)
    seen = set()
    for i, token in enumerate(tokens):
        if token.type == "heading_open":
            slug = re.sub(r"[^\w -]", "", tokens[i+1].content.lower()).replace(" ", "-")
            unique = slug
            index = 0
            while unique in seen:
                index += 1
                unique = f"{slug}-{index}"
            seen.add(unique)
            token.attrSet("id", unique)
        for child in token.children or []:
            for key in ("src", "href"):
                if value := child.attrGet(key):
                    child.attrSet(key, target(source, value))
    return md.renderer.render(tokens, md.options, {})


def html_path(slug):
    return "./" if slug == "index" else slug + ".html"


def page(slug, source, text, *, section=""):
    actions = ""
    if slug == "index":
        # Keep live GitHub badges on the README only. The site loads local assets.
        text = re.sub(r"^\[!\[.*?\]\(https://img\.shields\.io/.*$|^\[무료 다운로드\].*$", "", text, flags=re.M)
        actions = (f'<div class="actions"><a href="{REPO}/releases/latest">무료 다운로드</a>'
                   f'<a href="{REPO}">GitHub에서 보기</a><a href="{REPO}" aria-label="GitHub에서 KINDart Star 누르기">⭐ Star</a>'
                   '<a href="guide.html">사용 가이드</a></div>')
    title = text.splitlines()[0].lstrip("# ")
    if "KINDart" not in title:
        title += " | KINDart"
    if slug == "index":
        title = "DART·KIND 공시 작성 오픈소스 AI | KINDart DSD·KSD 편집과 재무제표 검증"
    intro = text.split("\n\n")[1].replace("**", "").replace("\n", " ")
    description = re.sub(r"\[([^]]+)\]\([^)]+\)", r"\1", intro)[:155]
    description = {
        "index": "상장회사 공시·회계 담당자를 위한 오픈소스 AI 프로그램입니다. DART DSD와 KIND KSD 편집, 엑셀 연동, 주석 대사, 전기 보고서 이월과 OpenDART 조사 이력 재사용을 지원합니다.",
        "guide": "KINDart 설치부터 OpenDART 인증키와 LLM공급자 연결, DSD·KSD 편집, 엑셀 반영, 공시 검증과 리서치까지 단계별로 안내합니다.",
        "faq": "KINDart가 이전 조사 자료를 활용하는 방식과 지원 파일, 운영체제, AI 이용 비용, 미공개 자료의 전송 범위, 로그 가림 설정과 오류 해결 방법을 확인하세요.",
        "examples": "공시 작성과 엑셀 연동, 재무제표 검증, 기업분석, IPO 조사와 자동화를 위한 예시 요청문과 결과 확인 방법을 업무별로 찾으세요.",
    }.get(slug, description)
    lang = "en" if slug == "en" else "ko"
    url = urljoin(BASE, "" if slug == "index" else slug + ".html")
    screenshot = "02-search.png" if section or slug == "reuse" else "05-viewer.png"
    if section in ("공시 문서 작성과 엑셀 연동", "재무제표와 주석 검증"):
        screenshot = "05-viewer.png"
    if section == "AI 모델과 도구 연결":
        screenshot = "04-settings.png"
    image = urljoin(BASE, "images/" + screenshot)
    nav = " ".join(f'<a href="{html_path(k)}">{v}</a>' for k, v in NAV.items())
    alternate = ""
    if slug in ("index", "en"):
        alternate = (f'<link rel="alternate" hreflang="ko" href="{BASE}">'
                     f'<link rel="alternate" hreflang="en" href="{BASE}en.html">')
    app = {"@type": "SoftwareApplication", "@id": BASE + "#app", "name": "KINDart",
           "operatingSystem": "Windows, macOS, Linux", "applicationCategory": "BusinessApplication",
           "url": BASE, "downloadUrl": REPO + "/releases/latest", "sameAs": REPO,
           "license": REPO + "/blob/main/LICENSE", "isAccessibleForFree": True,
           "inLanguage": "ko", "image": urljoin(BASE, "images/05-viewer.png")}
    article = bool(section) or slug in ("dart-open-source", "guide", "reuse")
    main = {"@type": "TechArticle" if article else "WebPage", "@id": url + "#content",
            "name": title, "url": url, "description": description, "inLanguage": lang,
            "image": image, "about": {"@id": app["@id"]}}
    if article:
        main.update(headline=text.splitlines()[0].lstrip("# "), articleSection=section or NAV[slug])
    if slug in ("index", "en"):
        main["mainEntity"] = {"@id": app["@id"]}
        app["description"] = description
    graph = [main, app]
    body = render(source, text)
    if slug != "index":
        trail = [("KINDart", BASE)]
        if section:
            trail.append(("업무별 사례", urljoin(BASE, "examples.html")))
        trail.append((text.splitlines()[0].lstrip("# "), url))
        graph.append({"@type": "BreadcrumbList", "itemListElement": [
            {"@type": "ListItem", "position": pos, "name": label, "item": dest}
            for pos, (label, dest) in enumerate(trail, 1)]})
    if section:
        header = (f'<div class="path"><a href="./">KINDart</a> / '
                  f'<a href="examples.html">업무별 사례</a> / {escape(section)}</div>')
        cta = (f'<div class="actions"><a href="{REPO}/releases/latest">KINDart 무료 다운로드</a>'
               '<a href="guide.html#프로그램-실행">처음 실행하는 방법</a></div>')
        body = header + body.replace("<h2 ", cta + "<h2 ", 1)
    schema = {"@context": "https://schema.org", "@graph": graph}
    if actions:
        body = body.replace("</p>", "</p>" + actions, 1)
    html = f"""<!doctype html>
<html lang="{lang}"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{escape(title)}</title><meta name="description" content="{escape(description)}">
<link rel="canonical" href="{url}">{alternate}
<meta property="og:title" content="{escape(title)}"><meta property="og:type" content="{'article' if article else 'website'}">
<meta property="og:site_name" content="KINDart"><meta property="og:locale" content="{'en_US' if lang == 'en' else 'ko_KR'}">
<meta name="twitter:card" content="summary_large_image">
<link rel="sitemap" type="application/xml" href="{BASE}sitemap.xml">
<meta property="og:description" content="{escape(description)}">
<meta property="og:url" content="{url}"><meta property="og:image" content="{image}">
<script type="application/ld+json">{json.dumps(schema, ensure_ascii=False)}</script>
<link rel="stylesheet" href="style.css"></head>
<body><nav>{nav}</nav><main>{body}</main>
<footer><a href="{REPO}">GitHub</a> · <a href="{REPO}/releases">Releases</a></footer></body></html>"""
    (OUT / (slug + ".html")).write_text(html, encoding="utf-8")
    return url


def build():
    OUT.mkdir(parents=True, exist_ok=True)
    urls = []
    old_pages = set()
    previous = OUT / "sitemap.xml"
    if previous.exists():
        from xml.etree import ElementTree
        for item in ElementTree.parse(previous).iterfind(".//{*}loc"):
            name = (item.text or "").removeprefix(BASE)
            if re.fullmatch(r"[a-z0-9-]+\.html", name):
                old_pages.add(name)
    for source, slug in PAGES.items():
        text = (ROOT / source).read_text(encoding="utf-8")
        if slug == "examples":
            intro, *cases = text.split('<a id="')
            text, contents = intro.split("**주제별로 시작하기**")
            groups = dict((key, label) for label, key in re.findall(r"\[([^\]]+)\]\(#([\w-]+)\)", contents))
            grouped = {}
            for case in cases:
                anchor, body = case.split('"></a>\n## ')
                if anchor in groups:
                    section = groups[anchor]
                    grouped[section] = {}
                grouped[section][anchor] = body.split("\n[자주 묻는 질문]")[0].strip()
            for section, articles in grouped.items():
                text += f"\n## {section}\n\n"
                links = {key: f"[{article.splitlines()[0]}](EXAMPLES.md#{key})"
                         for key, article in articles.items()}
                for anchor, body in articles.items():
                    text += f"- {links[anchor]}\n"
                    related = "".join(f"- {link}\n" for key, link in links.items() if key != anchor)
                    detail = ("# " + body + f"\n\n## 함께 볼 사례 · {section}\n\n" + related
                              + "\n[전체 사례](EXAMPLES.md) · [사용 가이드](USER_GUIDE.md) · [FAQ](FAQ.md)")
                    urls.append(page(anchor, source, detail, section=section))
        urls.append(page(slug, source, text))
    for name in old_pages - {url.removeprefix(BASE) for url in urls}:
        (OUT / name).unlink(missing_ok=True)
    images = OUT / "images"
    images.mkdir(exist_ok=True)
    for image in re.findall(r"docs/images/([\w.-]+\.png)", (ROOT / "README.md").read_text(encoding="utf-8")):
        shutil.copyfile(ROOT / "docs/images" / image, images / image)
    (OUT / "style.css").write_text("""
body{max-width:65rem;margin:auto;padding:0 5%;font:17px/1.8 system-ui,sans-serif;color:#18334a;overflow-wrap:anywhere}
.path{font-size:.9rem;color:#47677a;margin-top:1.6rem}.path+h1{margin-top:.6rem}
nav,footer{display:flex;gap:1.3rem;flex-wrap:wrap;padding:1.4rem 0;border-bottom:1px solid #dae2eb}
nav a:first-child{font-weight:800;margin-right:auto}a{color:#075ca3;text-underline-offset:4px}
h1,h2,h3{line-height:1.4;margin:2rem 0 1rem;word-break:keep-all}h1{font-size:clamp(1.7rem,4vw,2.5rem)}
table,pre{display:block;overflow:auto}td,th{padding:.55rem;border-bottom:1px solid #dae2eb;text-align:left}
th,blockquote,pre{background:#f1f6fa}blockquote,pre{margin:1rem 0;padding:.6rem 1.3rem;border-left:4px solid #197569}
.actions{display:flex;flex-wrap:wrap;gap:.65rem;margin:1.4rem 0 2rem}
.actions a{border:1px solid #b7cbd8;border-radius:.5rem;text-decoration:none;padding:.5rem 1rem;font-weight:650}
.actions a:first-child{background:#075ca3;color:#fff;border-color:#075ca3}
.actions a:hover,.actions a:focus-visible{text-decoration:underline}
@media(max-width:600px){nav{gap:.5rem 1rem}.actions{display:grid;grid-template-columns:1fr 1fr}.actions a{padding:.6rem .25rem;text-align:center;font-size:.9rem}}
img{max-width:100%;height:auto}footer{margin-top:3rem;border-top:1px solid #dae2eb}
""", encoding="utf-8")
    sitemap = '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
    (OUT / "sitemap.xml").write_text(sitemap + "".join(
        f"<url><loc>{url}</loc></url>" for url in urls) + "</urlset>", encoding="utf-8")
    # GitHub project sites cannot set the host-wide robots.txt.
    (OUT / "robots.txt").write_text(f"User-agent: *\nAllow: /\nSitemap: {BASE}sitemap.xml\n", encoding="utf-8")


if __name__ == "__main__":
    build()
