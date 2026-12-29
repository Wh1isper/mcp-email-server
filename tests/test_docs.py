"""Source contracts shared by Python-only CI and the Node-free sdist rebuild."""

import re
from pathlib import Path

import pytest
import yaml

REPOSITORY = Path(__file__).resolve().parents[1]
DOCS = REPOSITORY / "docs/src/content/docs"
PUBLIC = REPOSITORY / "docs/public"
ORIGIN = "https://mcp-email-server.wh1isper.top"
LOCALES = ("", "zh", "zh-tw", "ja", "ko", "de", "fr", "es", "pt-br")
CORE = {"index.mdx", "getting-started.md", "providers.md", "security.md"}
CREDENTIAL_EXAMPLE = re.compile(r"(?i)(?:password|token|secret)\s*=|#bootstrap=|Bearer\s+\S+|https?://[^/\s]+@")


def test_real_pages_have_unique_localized_metadata() -> None:
    titles: set[str] = set()
    descriptions: set[str] = set()
    for page in DOCS.rglob("*.md*"):
        start, frontmatter, body = page.read_text(encoding="utf-8").split("---\n", 2)
        assert not start and body.strip(), page
        data = yaml.safe_load(frontmatter)
        for field, seen in (("title", titles), ("description", descriptions)):
            value = data[field]
            assert isinstance(value, str) and value.strip() and value not in seen, page
            seen.add(value)
        if page.parent.name == "blog":
            assert data["date_published"] == "2026-12-18"
        else:
            assert "date_published" not in data
        assert not re.search(r"\]\((?!https?:)[^)]*\.mdx?(?:#|\))", body), page
    assert len(titles) == 64


@pytest.mark.parametrize("slug", ("configuration", "tools", "guides", "providers", "transports"))
def test_legacy_github_docs_point_to_the_authored_pages(slug: str) -> None:
    pointer = REPOSITORY / "docs" / f"{slug}.md"
    text = pointer.read_text(encoding="utf-8")
    assert f"]({ORIGIN}/{slug}/)" in text
    assert f"](./src/content/docs/{slug}.md)" in text
    assert (DOCS / pointer.name).is_file()
    assert not CREDENTIAL_EXAMPLE.search(text)


@pytest.mark.parametrize("locale", LOCALES)
def test_localized_agent_index_covers_only_authored_pages(locale: str) -> None:
    root = DOCS / locale
    pages = {page.relative_to(root) for page in root.rglob("*.md*") if page.relative_to(root).parts[0] not in LOCALES}
    assert {page.as_posix() for page in pages} >= CORE
    assert len(pages) == {"": 21, "zh": 15}.get(locale, 4)
    base = f"{ORIGIN}/{locale}/" if locale else f"{ORIGIN}/"
    urls = {base if page.name == "index.mdx" else base + page.with_suffix("").as_posix() + "/" for page in pages}
    text = (PUBLIC / locale / "llms.txt").read_text(encoding="utf-8")
    links = re.findall(r"\[[^\]\n]+\]\(([^\s)]+)\)", text)
    assert re.match(r"# mcp-email-server\n\n> \S", text)
    assert len(links) == len(urls) and set(links) == urls
    for expected in (
        "uvx mcp-email-server@latest ui",
        "uvx mcp-email-server@latest stdio",
        "`add_email_account`",
        "SMTP",
        "`send`",
        "MCP",
    ):
        assert expected in text
    assert not CREDENTIAL_EXAMPLE.search(text)
    if not locale:
        assert "`uvx mcp-email-server@latest ui` in your own terminal" in text
        assert "V2 removed `add_email_account`" in text
        assert "Never ask a user to share a credential or a one-time UI link in chat or via MCP." in text


def test_chinese_quickstart_keeps_credentials_out_of_mcp() -> None:
    text = (REPOSITORY / "README.zh-CN.md").read_text(encoding="utf-8")
    assert "uvx mcp-email-server@latest ui" in text
    assert "`add_email_account`" in text
    assert not CREDENTIAL_EXAMPLE.search(text)


def test_provider_anchors_match_frontend_and_readmes() -> None:
    presets = (REPOSITORY / "frontend/src/providerPresets.ts").read_text(encoding="utf-8")
    assert f"const documentationOrigin = '{ORIGIN}'" in presets
    expected = set(re.findall(r"\bguide: '([a-z0-9-]+)'", presets))
    assert len(expected) == 12
    for locale in LOCALES:
        source = (DOCS / locale / "providers.md").read_text(encoding="utf-8")
        assert set(re.findall(r"^## .* \{#([a-z0-9-]+)\}$", source, re.MULTILINE)) >= expected, locale
    for readme, prefix in (("README.md", ""), ("README.zh-CN.md", "zh/")):
        text = (REPOSITORY / readme).read_text(encoding="utf-8")
        assert set(re.findall(rf"{re.escape(ORIGIN)}/{prefix}providers/#([a-z0-9-]+)", text)) == expected


def test_documentation_uses_the_console_mark() -> None:
    assert (PUBLIC / "favicon.svg").read_bytes() == (REPOSITORY / "frontend/public/mark.svg").read_bytes()
