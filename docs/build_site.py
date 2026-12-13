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
    "THIRD_PARTY_NOTICES.md": "sources",
    "docs/SUPPORT.md": "support",
}
NAV = {"index": "KINDart", "guide": "사용 가이드", "examples": "업무별 사례",
       "faq": "FAQ", "support": "지원 범위", "sources": "출처", "en": "English"}


def target(source, href):
    if href.startswith(("https:", "http:", "#", "mailto:")):
        return href
    name, _, anchor = href.partition("#")
    path = (ROOT / source).parent.joinpath(name).resolve().relative_to(ROOT).as_posix()
    if path == "docs/EXAMPLES.md" and anchor:
        return anchor + ".html"
    if path in PAGES:
        return PAGES[path] + ".html" + ("#" + anchor if anchor else "")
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


def page(slug, source, text):
    title = text.splitlines()[0].lstrip("# ")
    if "KINDart" not in title:
        title += " | KINDart"
    intro = text.split("\n\n")[1].replace("**", "")
    description = re.sub(r"\[([^]]+)\]\([^)]+\)", r"\1", intro)[:155]
    lang = "en" if slug == "en" else "ko"
    url = urljoin(BASE, "" if slug == "index" else slug + ".html")
    image = urljoin(BASE, "images/05-viewer.png")
    nav = " ".join(f'<a href="{k}.html">{v}</a>' for k, v in NAV.items())
    alternate = ""
    if slug in ("index", "en"):
        alternate = (f'<link rel="alternate" hreflang="ko" href="{BASE}">'
                     f'<link rel="alternate" hreflang="en" href="{BASE}en.html">')
    schema = {"@context": "https://schema.org", "@type": "BreadcrumbList",
              "itemListElement": [{"@type": "ListItem", "position": 1, "name": "KINDart", "item": BASE},
                                  {"@type": "ListItem", "position": 2, "name": title, "item": url}]}
    if slug == "index":
        schema = {"@context": "https://schema.org", "@type": "SoftwareApplication",
                  "name": "KINDart", "operatingSystem": "Windows, macOS, Linux",
                  "applicationCategory": "BusinessApplication", "url": BASE,
                  "downloadUrl": REPO + "/releases/latest", "description": description}
    html = f"""<!doctype html>
<html lang="{lang}"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{escape(title)}</title><meta name="description" content="{escape(description)}">
<link rel="canonical" href="{url}">{alternate}
<meta property="og:title" content="{escape(title)}"><meta property="og:type" content="website">
<meta property="og:description" content="{escape(description)}">
<meta property="og:url" content="{url}"><meta property="og:image" content="{image}">
<script type="application/ld+json">{json.dumps(schema, ensure_ascii=False)}</script>
<link rel="stylesheet" href="style.css"></head>
<body><nav>{nav}</nav><main>{render(source, text)}</main>
<footer><a href="{REPO}">GitHub</a> · <a href="{REPO}/releases">Releases</a></footer></body></html>"""
    (OUT / (slug + ".html")).write_text(html, encoding="utf-8")
    return url


def build():
    OUT.mkdir(parents=True, exist_ok=True)
    urls = []
    for source, slug in PAGES.items():
        text = (ROOT / source).read_text(encoding="utf-8")
        if slug == "examples":
            intro, *cases = text.split('<a id="')
            text = intro
            for case in cases:
                anchor, body = case.split('"></a>\n## ')
                body = body.split("\n[자주 묻는 질문]")[0].strip()
                title = body.splitlines()[0]
                text += f"- [{title}](EXAMPLES.md#{anchor})\n"
                urls.append(page(anchor, source, "# " + body + "\n\n[전체 사례](EXAMPLES.md) · [FAQ](FAQ.md)"))
        urls.append(page(slug, source, text))
    images = OUT / "images"
    images.mkdir(exist_ok=True)
    for image in re.findall(r"docs/images/([\w.-]+\.png)", (ROOT / "README.md").read_text(encoding="utf-8")):
        shutil.copyfile(ROOT / "docs/images" / image, images / image)
    (OUT / "style.css").write_text("""
body{max-width:65rem;margin:auto;padding:0 5%;font:17px/1.8 system-ui,sans-serif;color:#18334a;overflow-wrap:anywhere}
nav,footer{display:flex;gap:1.3rem;flex-wrap:wrap;padding:1.4rem 0;border-bottom:1px solid #dae2eb}
nav a:first-child{font-weight:800;margin-right:auto}a{color:#075ca3;text-underline-offset:4px}
h1,h2,h3{line-height:1.4;margin:2rem 0 1rem;word-break:keep-all}h1{font-size:clamp(1.7rem,4vw,2.5rem)}
table,pre{display:block;overflow:auto}td,th{padding:.55rem;border-bottom:1px solid #dae2eb;text-align:left}
th,blockquote,pre{background:#f1f6fa}blockquote,pre{margin:1rem 0;padding:.6rem 1.3rem;border-left:4px solid #197569}
img{max-width:100%;height:auto}footer{margin-top:3rem;border-top:1px solid #dae2eb}
""", encoding="utf-8")
    sitemap = '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
    (OUT / "sitemap.xml").write_text(sitemap + "".join(
        f"<url><loc>{url}</loc></url>" for url in urls) + "</urlset>", encoding="utf-8")
    (OUT / "robots.txt").write_text(f"User-agent: *\nAllow: /\nSitemap: {BASE}sitemap.xml\n", encoding="utf-8")


if __name__ == "__main__":
    build()
