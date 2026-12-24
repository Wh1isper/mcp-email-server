import json
import re
import tomllib
from pathlib import Path

REPOSITORY = Path(__file__).resolve().parents[1]


def test_registry_manifest_matches_pypi_release_and_stdio_entry_point() -> None:
    manifest = json.loads((REPOSITORY / "server.json").read_text(encoding="utf-8"))
    project = tomllib.loads((REPOSITORY / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    readme = (REPOSITORY / project["readme"]).read_text(encoding="utf-8")

    assert manifest["$schema"] == "https://static.modelcontextprotocol.io/schemas/2025-12-11/server.schema.json"
    assert manifest["name"] == "io.github.Wh1isper/mcp-email-server"
    assert re.findall(r"<!-- mcp-name: (\S+) -->", readme) == [manifest["name"]]
    assert 1 <= len(manifest["description"]) <= 100
    assert manifest["repository"] == {"url": project["urls"]["Repository"], "source": "github"}
    assert manifest["websiteUrl"] == project["urls"]["Documentation"]
    assert manifest["version"] == project["version"]
    assert manifest["packages"] == [
        {
            "registryType": "pypi",
            "registryBaseUrl": "https://pypi.org",
            "identifier": project["name"],
            "version": project["version"],
            "runtimeHint": "uvx",
            "transport": {"type": "stdio"},
            "packageArguments": [{"type": "positional", "value": "stdio", "isRequired": True}],
        }
    ]
    assert "remotes" not in manifest


def test_glama_manifest_declares_project_maintainer() -> None:
    manifest = json.loads((REPOSITORY / "glama.json").read_text(encoding="utf-8"))

    assert manifest["$schema"] == "https://glama.ai/mcp/schemas/server.json"
    assert manifest["maintainers"] == ["Wh1isper"]


def test_registry_icons_reference_the_adaptive_mark_and_readme_rasters() -> None:
    manifest = json.loads((REPOSITORY / "server.json").read_text(encoding="utf-8"))
    raw = "https://raw.githubusercontent.com/Wh1isper/mcp-email-server/main/"
    png_icons = [
        {
            "src": f"{raw}.github/assets/brand-mark-{theme}.png",
            "mimeType": "image/png",
            "sizes": ["512x512"],
            "theme": theme,
        }
        for theme in ("light", "dark")
    ]
    assert manifest["icons"] == [
        *png_icons,
        {"src": f"{raw}frontend/public/mark.svg", "mimeType": "image/svg+xml", "sizes": ["any"]},
    ]
    for readme in ("README.md", "README.zh-CN.md"):
        text = (REPOSITORY / readme).read_text(encoding="utf-8")
        assert all(str(icon["src"]) in text for icon in png_icons)
