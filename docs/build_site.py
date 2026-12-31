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
import subprocess
from urllib.parse import urljoin

from markdown_it import MarkdownIt

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "build/site"
BASE = "https://nkink.github.io/openKINDart/"
REPO = "https://github.com/nKiNk/openKINDart"
settings = json.loads((ROOT / "docs/site.json").read_text(encoding="utf-8"))
GTM = settings.get("gtm", "")
if GTM and not re.fullmatch(r"GTM-[A-Z0-9]+", GTM):
    raise ValueError("Invalid container ID")
GA4 = settings["ga4"]
GOOGLE = settings["google_site_verification"]
if GA4 and not re.fullmatch(r"G-[A-Z0-9]+", GA4):
    raise ValueError("Invalid GA4 measurement ID")
if GOOGLE and not re.fullmatch(r"[A-Za-z0-9_-]+", GOOGLE):
    raise ValueError("Invalid Google verification value")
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
GUIDES = {p.stem for p in (ROOT / "docs/guides").glob("*.md")}
PAGES.update({f"docs/guides/{slug}.md": slug for slug in sorted(GUIDES)})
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


def download_links(lang):
    assets = [("windows", "Windows x64", "kindart.exe"),
              ("macos", "macOS Apple Silicon", "KINDart-mac.zip"),
              ("linux", "Linux x64", "kindart-linux")]
    label = "Free download" if lang == "en" else "무료 다운로드"
    links = "".join(
        f'<a data-platform="{platform}" data-asset="{file}" '
        f'href="{REPO}/releases/latest/download/{file}">{name}</a>'
        for platform, name, file in assets)
    more = "Release notes &amp; checksums" if lang == "en" else "버전 정보 및 체크섬"
    return (f'<div id="download"><strong>{label}</strong><div class="actions">{links}</div>'
            f'<a href="{REPO}/releases/latest">{more}</a></div>')


def analytics_controls(lang):
    if not GA4:
        return ""
    if lang == "en":
        title, yes, no = "Analytics settings", "Allow", "Decline"
        notice = "Allow Google Analytics cookies to measure visits, referrals and download clicks on this website?"
        fallback = "Analytics is off. The settings script has not loaded."
        policy = "How Google uses data"
    else:
        title, yes, no = "방문 통계 설정", "허용", "거절"
        notice = "방문 경로와 다운로드 클릭을 분석하기 위해 이 홈페이지에서 Google Analytics 쿠키를 허용하시겠습니까?"
        fallback = "설정 스크립트가 로드되지 않아 방문 통계 수집이 꺼져 있습니다."
        policy = "Google의 데이터 사용 안내"
    return (f'<details id="visit-options"><summary id="analytics-settings">{title}'
            '<span id="visit-state" aria-live="polite"></span></summary>'
            f'<div id="analytics-choice"><span id="visit-message">{fallback}</span>'
            f'<div id="visit-controls" hidden>{notice} '
            f'<a href="https://policies.google.com/technologies/partner-sites">{policy}</a>'
            f'<div><button data-choice="yes">{yes}</button> <button data-choice="no">{no}</button>'
            '</div></div></div></details>')


def page(slug, source, text, *, section=""):
    actions = ""
    if slug == "index":
        # Keep live GitHub badges on the README only. The site loads local assets.
        text = re.sub(r"^\[!\[.*?\]\(https://img\.shields\.io/.*$|^\[무료 다운로드\].*$|^KINDart의 공식 GitHub 저장소는 .*$", "", text, flags=re.M)
        actions = (download_links("ko") + f'<div class="actions"><a href="{REPO}">KINDart 공식 GitHub 저장소 · nKiNk/openKINDart</a>'
                   f'<a href="{REPO}" aria-label="GitHub에서 KINDart Star 누르기">⭐ Star</a>'
                   '<a href="guide.html">사용 가이드</a></div>')
    elif slug == "en":
        actions = download_links("en")
    title = text.splitlines()[0].lstrip("# ")
    if "KINDart" not in title:
        title += " | KINDart"
    if slug == "index":
        title = "KINDart 공식 홈페이지 | DART·KIND 공시 자동화 AI"
    intro = text.split("\n\n")[1].replace("**", "").replace("\n", " ")
    description = re.sub(r"\[([^]]+)\]\([^)]+\)", r"\1", intro)[:155]
    description = {
        "index": "KINDart는 상장회사를 위한 오픈소스 공시 자동화 AI입니다. 공식 GitHub 저장소 nKiNk/openKINDart에서 소스 코드와 최신 버전을 받을 수 있습니다. DART·KIND 공시 작성, 엑셀 연동, 재무제표 검증과 OpenDART 조사를 지원합니다.",
        "guide": "KINDart 설치부터 OpenDART 인증키와 LLM공급자 연결, DSD·KSD 편집, 엑셀 반영, 공시 검증과 리서치까지 단계별로 안내합니다.",
        "faq": "KINDart가 이전 조사 자료를 활용하는 방식과 지원 파일, 운영체제, AI 이용 비용, LLM공급자 설정, 로그 가림 설정과 오류 해결 방법을 확인하세요.",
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
    if slug not in ("index", "en", "guide"):
        nav += ' <a href="./#download">다운로드</a>'
    alternate = ""
    if slug in ("index", "en"):
        alternate = (f'<link rel="alternate" hreflang="ko" href="{BASE}">'
                     f'<link rel="alternate" hreflang="en" href="{BASE}en.html">')
    app = {"@type": "SoftwareApplication", "@id": BASE + "#app", "name": "KINDart",
           "operatingSystem": "Windows, macOS, Linux", "applicationCategory": "BusinessApplication",
           "url": BASE, "downloadUrl": REPO + "/releases/latest", "sameAs": REPO,
           "license": REPO + "/blob/main/LICENSE", "isAccessibleForFree": True,
           "inLanguage": "ko", "image": urljoin(BASE, "images/05-viewer.png")}
    article = bool(section) or slug in GUIDES or slug in ("dart-open-source", "guide", "reuse")
    main = {"@type": "TechArticle" if article else "WebPage", "@id": url + "#content",
            "name": title, "url": url, "description": description, "inLanguage": lang,
            "image": image, "about": {"@id": app["@id"]}}
    main["isPartOf"] = {"@id": BASE + "#site"}
    if article:
        main["publisher"] = {"@type": "Person", "name": "nKiNk", "url": "https://github.com/nKiNk"}
        main.update(headline=text.splitlines()[0].lstrip("# "), articleSection=section or NAV.get(slug, "공시 업무 가이드"))
    if slug in ("index", "en"):
        main["mainEntity"] = {"@id": app["@id"]}
        app["description"] = description
    app["alternateName"] = "openKINDart"
    site = {"@type": "WebSite", "@id": BASE + "#site", "url": BASE,
            "name": "KINDart", "alternateName": "openKINDart", "inLanguage": ["ko", "en"]}
    graph = [main, app, site]
    if slug in ("index", "en"):
        source_code = {
            "@type": "SoftwareSourceCode", "@id": BASE + "#source",
            "name": "KINDart", "alternateName": "openKINDart", "codeRepository": REPO, "url": REPO,
            "license": app["license"], "programmingLanguage": ["Python", "JavaScript"],
            "targetProduct": {"@id": app["@id"]},
        }
        app.update(isBasedOn={"@id": source_code["@id"]},
                   featureList=["DART DSD", "KIND KSD", "Excel", "OpenDART", "MCP", "Ollama"])
        graph.append(source_code)
    if slug == "agent-skills":
        skills = sorted(re.findall(r"\]\(\.\./\.\./data/agent_skills/([a-z0-9-]+)/SKILL.md\)", text))
        bundled = sorted(p.parent.name for p in (ROOT / "data/agent_skills").glob("*/SKILL.md"))
        if not skills or skills != bundled:
            raise ValueError("Update the agent skills guide to match bundled SKILL.md files")
        main["hasPart"] = [
            {"@type": "DigitalDocument", "name": name,
             "url": f"{REPO}/blob/main/data/agent_skills/{name}/SKILL.md"}
            for name in skills
        ]
    if article:
        citations = list(dict.fromkeys(
            target(source, href) for href in re.findall(r"\]\(([^)]+)\)", text)
            if href.startswith(("https://github.com/nKiNk/openKINDart/blob/", "../core/"))
        ))
        if citations:
            main["citation"] = citations
    body = render(source, text)
    if slug != "index":
        trail = [("KINDart", BASE)]
        if section:
            trail.append(("업무별 사례", urljoin(BASE, "examples.html")))
        trail.append((text.splitlines()[0].lstrip("# "), url))
        graph.append({"@type": "BreadcrumbList", "itemListElement": [
            {"@type": "ListItem", "position": pos, "name": label, "item": dest}
            for pos, (label, dest) in enumerate(trail, 1)]})
    if slug in GUIDES:
        body += ('<div class="actions"><a href="./#download">KINDart 무료 다운로드</a>'
                 '<a href="guide.html#프로그램-실행">처음 실행하는 방법</a>'
                 '<a href="examples.html">업무별 사례</a></div>')
    if slug == "guide":
        body = body.replace('<h3 id="프로그램-실행">프로그램 실행</h3>',
                            '<h3 id="프로그램-실행">프로그램 실행</h3>' + download_links(lang))
    if slug in ("index", "en"):
        label = "Documentation index" if lang == "en" else "문서 색인"
        body += f'<p><a href="llms.txt">{label} (llms.txt)</a></p>'
    if section:
        header = (f'<div class="path"><a href="./">KINDart</a> / '
                  f'<a href="examples.html">업무별 사례</a> / {escape(section)}</div>')
        cta = ('<div class="actions"><a href="./#download">KINDart 무료 다운로드</a>'
               '<a href="guide.html#프로그램-실행">처음 실행하는 방법</a></div>')
        body = header + body.replace("<h2 ", cta + "<h2 ", 1)
    schema = {"@context": "https://schema.org", "@graph": graph}
    if actions:
        body = body.replace("</p>", "</p>" + actions, 1)
    verification = f'<meta name="google-site-verification" content="{GOOGLE}">' if GOOGLE and slug == "index" else ""
    analytics = f'<script defer src="analytics.js?v=2" data-ga4="{GA4}" data-gtm="{GTM}"></script>' if GA4 else ""
    repository_label = "KINDart on GitHub" if lang == "en" else "KINDart 공식 GitHub 저장소"
    html = f"""<!doctype html>
<html lang="{lang}"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{escape(title)}</title><meta name="description" content="{escape(description)}">
<link rel="canonical" href="{url}">{alternate}
<meta property="og:title" content="{escape(title)}"><meta property="og:type" content="{'article' if article else 'website'}">
<meta property="og:site_name" content="KINDart"><meta property="og:locale" content="{'en_US' if lang == 'en' else 'ko_KR'}">
<meta name="robots" content="max-image-preview:large">
<meta name="twitter:card" content="summary_large_image">
<link rel="sitemap" type="application/xml" href="{BASE}sitemap.xml">
<meta property="og:description" content="{escape(description)}">
<meta property="og:url" content="{url}"><meta property="og:image" content="{image}">
<script type="application/ld+json">{json.dumps(schema, ensure_ascii=False)}</script>
<link rel="stylesheet" href="style.css?v=2">{verification}{analytics}</head>
<body><nav>{nav}</nav>{analytics_controls(lang)}<main>{body}</main>
<footer><a href="{REPO}">{repository_label} · nKiNk/openKINDart</a> · <a href="{REPO}/releases">Releases</a></footer></body></html>"""
    (OUT / (slug + ".html")).write_text(html, encoding="utf-8")
    return url


def sitemap_entry(url):
    # Use a committed document date only for pages with a dedicated source.
    name = url.removeprefix(BASE).removesuffix(".html") or "index"
    source = next((path for path, slug in PAGES.items() if slug == name), None)
    stamp = ""
    if source and name != "examples" and (ROOT / ".git").exists() and shutil.which("git"):
        result = subprocess.run(
            ["git", "log", "-1", "--format=%cs", "--", source],
            cwd=ROOT, capture_output=True, text=True,
        )
        day = result.stdout.strip()
        if result.returncode == 0 and re.fullmatch(r"\d{4}-\d{2}-\d{2}", day):
            stamp = f"<lastmod>{day}</lastmod>"
    return f"<url><loc>{escape(url)}</loc>{stamp}</url>"


def write_document_index(urls, cases):
    """Keep the plain-text guide in sync with the public, canonical pages."""
    lines = [
        "# KINDart (openKINDart)", "",
        "> Korean corporate disclosure software for DART (.dsd) and KIND (.ksd). "
        "Local editing, Excel integration, financial statement checks and OpenDART research.", "",
        "상장회사 공시·회계 담당자를 위한 Apache-2.0 오픈소스입니다. "
        "새 조사에서 저장한 근거를 먼저 확인합니다. 실제 제출은 공식 작성기에서 진행합니다.", "",
        f"- [GitHub]({REPO})", f"- [Download]({REPO}/releases/latest)"
    ]
    priority = ["index", "en", "dart-open-source", "verification", "reuse", "support",
                "work-history", "guide", "faq", "agent-skills"]
    links = {}
    for filename, slug in PAGES.items():
        links[slug] = (ROOT / filename).read_text(encoding="utf-8").splitlines()[0].removeprefix("# ")
    groups = {"제품과 검증 근거": {k: links.pop(k) for k in priority}, "활용 가이드": links}
    seen = set()
    for section, items in [*groups.items(), *cases.items()]:
        lines.extend(["", "## " + section, ""])
        for slug, heading in items.items():
            url = urljoin(BASE, html_path(slug))
            lines.append(f"- [{heading}]({url})")
            seen.add(url)
    if seen != set(urls):
        raise ValueError("Document index differs from sitemap")
    (OUT / "llms.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")


def build():
    OUT.mkdir(parents=True, exist_ok=True)
    for proof in (ROOT / "docs/verification").glob("google*.html"):
        if not re.fullmatch(r"google[a-f0-9]+\.html", proof.name) or proof.read_bytes().strip() != (
            f"google-site-verification: {proof.name}".encode()
        ):
            raise ValueError(f"Invalid verification file: {proof.name}")
        shutil.copyfile(proof, OUT / proof.name)
    if GA4:
        shutil.copyfile(ROOT / "docs/analytics.js", OUT / "analytics.js")
    else:
        (OUT / "analytics.js").unlink(missing_ok=True)
    urls = []
    case_titles = {}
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
                case_titles[section] = {k: v.splitlines()[0] for k, v in articles.items()}
                for anchor, body in articles.items():
                    text += f"- {links[anchor]}\n"
                    related = "".join(f"- {link}\n" for key, link in links.items() if key != anchor)
                    detail = ("# " + body + f"\n\n## 함께 볼 사례 · {section}\n\n" + related
                              + "\n[전체 사례](EXAMPLES.md) · [사용 가이드](USER_GUIDE.md) · [FAQ](FAQ.md)")
                    urls.append(page(anchor, source, detail, section=section))
        urls.append(page(slug, source, text))
    if len(set(urls)) != len(urls):
        raise ValueError("Duplicate site URL")
    write_document_index(urls, case_titles)
    for name in old_pages - {url.removeprefix(BASE) for url in urls}:
        (OUT / name).unlink(missing_ok=True)
    fonts = OUT / "fonts"
    fonts.mkdir(exist_ok=True)
    for name in ("PretendardVariable.woff", "LICENSE-Pretendard.txt"):
        shutil.copyfile(ROOT / "server/ui/static/fonts" / name, fonts / name)
    images = OUT / "images"
    images.mkdir(exist_ok=True)
    for image in re.findall(r"docs/images/([\w.-]+\.png)", (ROOT / "README.md").read_text(encoding="utf-8")):
        shutil.copyfile(ROOT / "docs/images" / image, images / image)
    (OUT / "style.css").write_text("""
@font-face{font-family:"Pretendard Variable";font-weight:100 900;font-style:normal;font-display:swap;src:local("Pretendard Variable"),url("fonts/PretendardVariable.woff") format("woff")}
body{max-width:65rem;margin:auto;padding:0 5%;font:17px/1.8 "Pretendard Variable",Pretendard,system-ui,sans-serif;color:#18334a;overflow-wrap:anywhere}
.path{font-size:.9rem;color:#47677a;margin-top:1.6rem}.path+h1{margin-top:.6rem}
nav,footer{display:flex;gap:1.3rem;flex-wrap:wrap;padding:1.4rem 0;border-bottom:1px solid #dae2eb}
nav a:first-child{font-weight:800;margin-right:auto}a{color:#075ca3;text-underline-offset:4px}
h1,h2,h3{line-height:1.4;margin:2rem 0 1rem;word-break:keep-all}h1{font-size:clamp(1.7rem,4vw,2.5rem)}
table,pre{display:block;overflow:auto}td,th{padding:.55rem;border-bottom:1px solid #dae2eb;text-align:left}
th,blockquote,pre{background:#f1f6fa}blockquote,pre{margin:1rem 0;padding:.6rem 1.3rem;border-left:4px solid #197569}
#download{margin:1.4rem 0;padding:1rem;background:#f1f6fa;border-radius:.6rem}
#download .actions{margin:.5rem 0}
#download .actions a{background:#075ca3;color:white;text-align:center}
#download>a{font-size:.9rem}
#visit-options{font-size:.92rem;margin:.6rem 0}
#visit-options summary{cursor:pointer;color:#075ca3;margin-left:auto;width:fit-content;padding:.25rem .45rem;font-weight:600}
#visit-state:not(:empty)::before{content:" · "}
#analytics-choice{background:#f1f6fa;padding:1rem 1.25rem;border:1px solid #cbdde8;border-radius:.6rem;word-break:keep-all}
#visit-controls>div{display:flex;gap:.6rem;margin-top:.65rem}
#visit-controls button{font:inherit;font-weight:600;color:#075ca3;background:white;border:1px solid #92b4cc;padding:.36rem 1.35rem;cursor:pointer;border-radius:.4rem}
#visit-controls button:hover{background:#e4eff7}
#visit-message:not(:empty){display:block}
.actions{display:flex;flex-wrap:wrap;gap:.65rem;margin:1.4rem 0 2rem}
.actions a{border:1px solid #b7cbd8;border-radius:.5rem;text-decoration:none;padding:.5rem 1rem;font-weight:650}
.actions a:first-child{background:#075ca3;color:#fff;border-color:#075ca3}
.actions a:hover,.actions a:focus-visible{text-decoration:underline}
@media(max-width:600px){#download .actions{grid-template-columns:1fr}nav{gap:.5rem 1rem}.actions{display:grid;grid-template-columns:1fr 1fr}.actions a{padding:.6rem .25rem;text-align:center;font-size:.9rem}}
img{max-width:100%;height:auto}footer{margin-top:3rem;border-top:1px solid #dae2eb}
""", encoding="utf-8")
    sitemap = '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
    (OUT / "sitemap.xml").write_text(sitemap + "".join(
        sitemap_entry(url) for url in urls) + "</urlset>", encoding="utf-8")
    # GitHub project sites cannot set the host-wide robots.txt.
    (OUT / "robots.txt").write_text(f"User-agent: *\nAllow: /\nSitemap: {BASE}sitemap.xml\n", encoding="utf-8")


if __name__ == "__main__":
    build()
