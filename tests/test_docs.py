import re
from pathlib import Path
from urllib.parse import urljoin

from mkdocs.config import load_config
from mkdocs.structure.files import get_files
from mkdocs.structure.nav import get_navigation

REPOSITORY = Path(__file__).resolve().parents[1]


def test_llms_index_links_to_each_published_documentation_page() -> None:
    config = load_config(config_file=str(REPOSITORY / "mkdocs.yml"))
    pages = get_navigation(get_files(config), config).pages
    expected = {urljoin(config.site_url, page.url) for page in pages}
    text = (Path(config.docs_dir) / "llms.txt").read_text(encoding="utf-8")
    links = re.findall(r"\[([^\]\n]+)\]\(([^\s)]+)\)", text)
    urls = [url for _, url in links]

    assert re.match(r"# mcp-email-server\n\n> \S", text)
    assert len(urls) == len(expected)
    assert set(urls) == expected
    assert urljoin(config.site_url, "validation/") in expected


def test_published_provider_anchors_match_readme_and_frontend_links() -> None:
    config = load_config(config_file=str(REPOSITORY / "mkdocs.yml"))
    files = get_files(config)
    providers = next(page for page in get_navigation(files, config).pages if page.file.src_uri == "providers.md")
    providers.read_source(config)
    providers.render(config, files)
    headings = {item.id for item in providers.toc.items[0].children}

    providers_url = urljoin(config.site_url, providers.url)
    readme = (REPOSITORY / "README.md").read_text(encoding="utf-8")
    presets = (REPOSITORY / "frontend/src/providerPresets.ts").read_text(encoding="utf-8")
    readme_anchors = set(re.findall(rf"{re.escape(providers_url)}#([a-z0-9-]+)", readme))
    preset_anchors = set(re.findall(r"\bguide: '([a-z0-9-]+)'", presets))

    assert f"const providersPage = '{providers_url}'" in presets
    assert readme_anchors and preset_anchors
    assert (readme_anchors | preset_anchors) <= headings


def test_robots_points_to_the_published_sitemap() -> None:
    config = load_config(config_file=str(REPOSITORY / "mkdocs.yml"))
    lines = (Path(config.docs_dir) / "robots.txt").read_text(encoding="utf-8").splitlines()

    assert f"Sitemap: {urljoin(config.site_url, 'sitemap.xml')}" in lines


def test_llms_quickstart_keeps_credentials_out_of_mcp() -> None:
    text = (REPOSITORY / "docs/llms.txt").read_text(encoding="utf-8")

    assert "`uvx mcp-email-server@latest ui` in your own terminal" in text
    assert "`uvx mcp-email-server@latest stdio`" in text
    assert "V2 removed `add_email_account`" in text
    assert "Never ask a user to share a credential or a one-time UI link in chat or via MCP." in text
    assert re.search(r"(?i)(?:password|token|secret)\s*=|#bootstrap=|Bearer\s+\S+|https?://[^/\s]+@", text) is None
