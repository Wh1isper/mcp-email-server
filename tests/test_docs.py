import json
import re
import subprocess
import sys
import xml.etree.ElementTree as ET
from html import unescape
from pathlib import Path
from urllib.parse import urljoin

import pytest
from mkdocs.config import load_config
from mkdocs.structure.files import get_files
from mkdocs.structure.nav import get_navigation

REPOSITORY = Path(__file__).resolve().parents[1]
EN_ROOT = "https://mcp-email-server.wh1isper.top/"
ZH_ROOT = f"{EN_ROOT}zh/"
BLOG_URL = "blog/local-email-mcp-architecture-and-imap-quirks/"
ARTICLE_DATE = "2026-12-18"
SOCIAL_IMAGE = "https://raw.githubusercontent.com/Wh1isper/mcp-email-server/main/.github/assets/ui-accounts.png"
PROVIDER_ANCHORS = {
    "gmail",
    "icloud",
    "yahoo",
    "fastmail",
    "zoho",
    "proton-mail-bridge",
    "outlook-microsoft-365",
    "qq-mail",
    "netease",
    "aliyun-mail",
    "tencent-exmail",
    "custom-imap-smtp",
}
CREDENTIAL_EXAMPLE = re.compile(r"(?i)(?:password|token|secret)\s*=|#bootstrap=|Bearer\s+\S+|https?://[^/\s]+@")


def _nav_urls(config_name: str) -> list[str]:
    config = load_config(config_file=str(REPOSITORY / config_name))
    return [page.url for page in get_navigation(get_files(config), config).pages]


@pytest.mark.parametrize(
    ("config_name", "root", "page_count"),
    [("mkdocs.yml", EN_ROOT, 21), ("mkdocs.zh.yml", ZH_ROOT, 15)],
)
def test_llms_index_links_to_each_published_documentation_page(config_name: str, root: str, page_count: int) -> None:
    config = load_config(config_file=str(REPOSITORY / config_name))
    page_urls = _nav_urls(config_name)
    text = (Path(config.docs_dir) / "llms.txt").read_text(encoding="utf-8")
    links = re.findall(r"\[[^\]\n]+\]\(([^\s)]+)\)", text)

    assert re.match(r"# mcp-email-server\n\n> \S", text)
    assert config.site_url == root
    assert len(links) == len(page_urls) == page_count
    assert set(links) == {urljoin(root, path) for path in page_urls}
    if root == ZH_ROOT:
        assert set(page_urls) == set(config.extra["i18n_paired_urls"])


@pytest.mark.parametrize(
    ("config_name", "readme_name"), [("mkdocs.yml", "README.md"), ("mkdocs.zh.yml", "README.zh-CN.md")]
)
def test_published_provider_anchors_match_readme_and_frontend_links(config_name: str, readme_name: str) -> None:
    config = load_config(config_file=str(REPOSITORY / config_name))
    files = get_files(config)
    providers = next(page for page in get_navigation(files, config).pages if page.file.src_uri == "providers.md")
    providers.read_source(config)
    providers.render(config, files)
    headings = {item.id for item in providers.toc.items[0].children}

    providers_url = urljoin(config.site_url, providers.url)
    readme = (REPOSITORY / readme_name).read_text(encoding="utf-8")
    presets = (REPOSITORY / "frontend/src/providerPresets.ts").read_text(encoding="utf-8")
    readme_anchors = set(re.findall(rf"{re.escape(providers_url)}#([a-z0-9-]+)", readme))
    preset_anchors = set(re.findall(r"\bguide: '([a-z0-9-]+)'", presets))

    # Frontend tests exercise the locale-specific URL builder; here verify that
    # its fixed documentation origin and anchors match both published pages.
    assert f"const documentationOrigin = '{EN_ROOT.rstrip('/')}'" in presets
    assert providers_url in {f"{EN_ROOT}providers/", f"{ZH_ROOT}providers/"}
    assert readme_anchors == PROVIDER_ANCHORS
    assert preset_anchors == PROVIDER_ANCHORS
    assert headings >= PROVIDER_ANCHORS


def test_robots_points_to_both_published_sitemaps() -> None:
    lines = (REPOSITORY / "docs/robots.txt").read_text(encoding="utf-8").splitlines()
    assert {line for line in lines if line.startswith("Sitemap:")} == {
        f"Sitemap: {EN_ROOT}sitemap.xml",
        f"Sitemap: {ZH_ROOT}sitemap.xml",
    }


def test_llms_quickstart_keeps_credentials_out_of_mcp() -> None:
    text = (REPOSITORY / "docs/llms.txt").read_text(encoding="utf-8")

    assert "`uvx mcp-email-server@latest ui` in your own terminal" in text
    assert "`uvx mcp-email-server@latest stdio`" in text
    assert "V2 removed `add_email_account`" in text
    assert "Never ask a user to share a credential or a one-time UI link in chat or via MCP." in text
    assert CREDENTIAL_EXAMPLE.search(text) is None


@pytest.mark.parametrize("name", ["docs_zh/llms.txt", "README.zh-CN.md"])
def test_chinese_quickstart_keeps_credentials_out_of_mcp(name: str) -> None:
    text = (REPOSITORY / name).read_text(encoding="utf-8")
    assert "uvx mcp-email-server@latest ui" in text
    assert "`add_email_account`" in text
    assert CREDENTIAL_EXAMPLE.search(text) is None


def _assert_localized_page(path: Path, canonical: str, switcher: dict[str, str], paired: bool) -> None:
    html = path.read_text(encoding="utf-8")
    head = html.split("</head>", 1)[0]
    assert re.findall(r'<link rel="canonical" href="([^"]+)">', head) == [canonical]
    alternates = re.findall(r'<link rel="alternate" hreflang="([^"]+)" href="([^"]+)">', head)
    expected = {**switcher, "x-default": switcher["en"]} if paired else {}
    assert len(alternates) == len(expected) and dict(alternates) == expected
    switcher_links = re.findall(r'<a href="([^"]+)" hreflang="([^"]+)"[^>]*class="md-select__link"', html)
    assert len(switcher_links) == len(switcher)
    assert {lang: url for url, lang in switcher_links} == switcher


def _assert_seo_metadata(path: Path, headline: str, description: str, canonical: str, lang: str, page_url: str) -> None:
    html = path.read_text(encoding="utf-8")
    head, body = html.split("</head>", 1)
    title = f"{headline} - mcp-email-server"
    article = page_url == BLOG_URL
    assert [unescape(text) for text in re.findall(r"<title>([^<]*)</title>", head)] == [title], path
    assert not re.search(r"<h[1-6]\b[^>]*>\s*(?:title|description|date_published):", body, re.IGNORECASE), path
    assert not re.search(
        r"(?:---|<hr\s*/?>)\s*(?:<p>)?\s*(?:title|description|date_published):", body, re.IGNORECASE
    ), path
    if page_url in {BLOG_URL, "validation/"}:
        assert '<pre class="mermaid">' in body, path

    expected = {
        "description": description,
        "og:type": "article" if article else "website",
        "og:site_name": "mcp-email-server",
        "og:locale": "zh_CN" if lang == "zh-Hans" else "en_US",
        "og:title": title,
        "og:description": description,
        "og:url": canonical,
        "og:image": SOCIAL_IMAGE,
        "twitter:card": "summary_large_image",
        "twitter:title": title,
        "twitter:description": description,
        "twitter:image": SOCIAL_IMAGE,
    }
    for name, value in expected.items():
        attribute = "property" if name.startswith("og:") else "name"
        pattern = rf'<meta {attribute}="{re.escape(name)}" content="([^"]*)">'
        assert [unescape(text) for text in re.findall(pattern, head)] == [value], (path, name)

    scripts = re.findall(r'<script type="application/ld\+json">(.*?)</script>', head, re.DOTALL)
    if article:
        assert [json.loads(script) for script in scripts] == [
            {
                "@context": "https://schema.org",
                "@type": "TechArticle",
                "headline": headline,
                "description": description,
                "url": canonical,
                "mainEntityOfPage": canonical,
                "inLanguage": lang,
                "datePublished": ARTICLE_DATE,
                "author": {"@type": "Person", "name": "wh1isper", "url": "https://github.com/wh1isper"},
            }
        ], path
        return
    if page_url:
        assert not scripts, path
        return
    assert len(scripts) == 1, path
    assert json.loads(scripts[0]) == {
        "@context": "https://schema.org",
        "@type": "SoftwareApplication",
        "name": "mcp-email-server",
        "applicationCategory": "DeveloperApplication",
        "operatingSystem": "Windows, macOS, Linux",
        "url": canonical,
        "downloadUrl": "https://pypi.org/project/mcp-email-server/",
        "codeRepository": "https://github.com/Wh1isper/mcp-email-server",
        "license": "https://opensource.org/license/bsd-3-clause",
        "description": description,
        "inLanguage": lang,
    }


def test_strict_dual_build_emits_reciprocal_language_links_and_sitemaps(tmp_path: Path) -> None:
    site = tmp_path / "site"
    en_pages = _nav_urls("mkdocs.yml")
    zh_pages = set(_nav_urls("mkdocs.zh.yml"))
    descriptions: set[str] = set()
    for config_name, output, root, pages in (
        ("mkdocs.yml", site, EN_ROOT, en_pages),
        ("mkdocs.zh.yml", site / "zh", ZH_ROOT, zh_pages),
    ):
        # Only the current interpreter, fixed MkDocs arguments and pytest's temporary path.
        subprocess.run(  # noqa: S603
            [sys.executable, "-m", "mkdocs", "build", "--strict", "-f", config_name, "-d", str(output)],
            cwd=REPOSITORY,
            check=True,
        )
        # This XML was just generated by the local build, not supplied by a client.
        locations = ET.parse(output / "sitemap.xml").findall(".//{*}loc")  # noqa: S314
        assert {entry.text for entry in locations} == {root + page_url for page_url in pages}

        config = load_config(config_file=str(REPOSITORY / config_name))
        lang = "zh-Hans" if root == ZH_ROOT else "en"
        nav_pages = get_navigation(get_files(config), config).pages
        docs_dir = Path(config.docs_dir)
        assert {page.file.src_uri for page in nav_pages} == {
            path.relative_to(docs_dir).as_posix() for path in docs_dir.rglob("*.md")
        }
        stable_anchors = {"getting-started/": {"cursor", "hermes-agent"}, "providers/": PROVIDER_ANCHORS}
        if root == EN_ROOT:
            stable_anchors["guides/"] = {"imap-only-accounts", "read-a-long-message-in-chunks"}
        else:
            stable_anchors["security/"] = {"permission-recipes"}
        for page_url, anchors in stable_anchors.items():
            html = (output / page_url / "index.html").read_text(encoding="utf-8")
            assert anchors <= set(re.findall(r'<h[23] id="([^"]+)"', html)), page_url

        for page in nav_pages:
            page.read_source(config)
            title = page.meta.get("title")
            description = page.meta.get("description")
            assert isinstance(title, str) and title.strip(), page.file.src_uri
            assert isinstance(description, str) and description.strip(), page.file.src_uri
            assert description not in descriptions, page.file.src_uri
            descriptions.add(description)
            assert page.markdown is not None and page.markdown.startswith("# "), page.file.src_uri
            frontmatter = (docs_dir / page.file.src_uri).read_text(encoding="utf-8").split("---\n", 2)[1]
            for key in ("title", "description"):
                assert re.search(rf'^{key}: ".*"$', frontmatter, re.MULTILINE), page.file.src_uri
            if page.url == BLOG_URL:
                assert f'date_published: "{ARTICLE_DATE}"' in frontmatter.splitlines(), page.file.src_uri
            _assert_seo_metadata(
                output / page.url / "index.html",
                title,
                description,
                root + page.url,
                lang,
                page.url,
            )

    for page_url in en_pages:
        paired = page_url in zh_pages
        switcher = {"en": EN_ROOT + page_url, "zh-Hans": ZH_ROOT + page_url if paired else ZH_ROOT}
        _assert_localized_page(site / page_url / "index.html", EN_ROOT + page_url, switcher, paired)
        if paired:
            _assert_localized_page(site / "zh" / page_url / "index.html", ZH_ROOT + page_url, switcher, paired)
