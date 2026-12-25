from __future__ import annotations

import json
import shutil
import tomllib
from pathlib import Path

import pytest

from dev.set_release_version import _LOCKED_PROJECT_VERSION, _VERSIONED_FILES, update_release_version

REPOSITORY = Path(__file__).resolve().parents[1]


def _version_tree(tmp_path: Path) -> Path:
    for relative in _VERSIONED_FILES:
        target = tmp_path / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(REPOSITORY / relative, target)
    return tmp_path


def _application_versions(root: Path) -> tuple[str, ...]:
    project = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]
    lock = (root / "uv.lock").read_text(encoding="utf-8")
    match = _LOCKED_PROJECT_VERSION.search(lock)
    assert match is not None
    registry = json.loads((root / "server.json").read_text(encoding="utf-8"))
    return (project, match["version"], registry["version"], *(package["version"] for package in registry["packages"]))


def test_release_version_updates_only_application_package_metadata(tmp_path: Path) -> None:
    root = _version_tree(tmp_path)
    plugin_path = Path("plugins/mcp-email-server/.codex-plugin/plugin.json")
    staged_plugin = root / plugin_path
    staged_plugin.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(REPOSITORY / plugin_path, staged_plugin)
    plugin_before = staged_plugin.read_bytes()
    registry_path = root / "server.json"
    registry = json.loads(registry_path.read_text(encoding="utf-8"))
    registry["packages"].append({**registry["packages"][0], "identifier": "another-package"})
    registry_path.write_text(json.dumps(registry), encoding="utf-8")
    versions = _application_versions(root)
    current = versions[0]
    assert versions == (current,) * 5
    major, minor, patch = (int(part) for part in current.split("."))
    first = f"{major + 1}.{minor + 1}.{patch + 1}"
    second = f"{major + 1}.{minor + 1}.{patch + 2}"

    assert update_release_version(root, f"v{first}") == first
    assert _application_versions(root) == (first,) * 5

    assert update_release_version(root, second) == second
    assert _application_versions(root) == (second,) * 5
    registry["version"] = second
    for package in registry["packages"]:
        package["version"] = second
    assert json.loads(registry_path.read_text(encoding="utf-8")) == registry
    assert staged_plugin.read_bytes() == plugin_before


@pytest.mark.parametrize("use_crlf", [False, True], ids=["as-checked-out", "crlf"])
def test_release_version_preserves_registry_formatting(tmp_path: Path, use_crlf: bool) -> None:
    root = _version_tree(tmp_path)
    registry_path = root / "server.json"
    original = registry_path.read_bytes()
    if use_crlf:
        original = original.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
        registry_path.write_bytes(original)
    assert b'"sizes": ["512x512"]' in original
    assert b'"sizes": ["any"]' in original

    current = _application_versions(root)[0]
    updated = "123.456.789"
    old_field = f'"version": "{current}"'.encode()
    new_field = f'"version": "{updated}"'.encode()
    assert original.count(old_field) == 1 + len(json.loads(original)["packages"])

    update_release_version(root, updated)
    assert registry_path.read_bytes() == original.replace(old_field, new_field)

    update_release_version(root, current)
    assert registry_path.read_bytes() == original


@pytest.mark.parametrize("indent", [None, 4])
def test_release_version_leaves_nested_registry_versions_untouched(tmp_path: Path, indent: int | None) -> None:
    root = _version_tree(tmp_path)
    registry_path = root / "server.json"
    current = _application_versions(root)[0]
    updated = "123.456.789"

    def render(direct_version: str) -> str:
        # Put packages before the root version and include matching versions at unrelated paths.
        package = {"metadata": {"version": current}, "version": direct_version}
        registry = {
            "metadata": {"packages": [{"version": current}], "text": f'café {{ "version": "{current}" }}'},
            "packages": [package, {"version": direct_version, "metadata": [{"version": current}]}],
            "version": direct_version,
        }
        # Escaped keys must be matched by their decoded names without rewriting the key tokens.
        return json.dumps(
            registry, indent=indent, separators=None if indent else (",", ":"), ensure_ascii=False
        ).replace('"packages"', r'"pack\u0061ges"')

    original = render(current).encode()
    registry_path.write_bytes(original)
    update_release_version(root, updated)
    assert registry_path.read_bytes() == render(updated).encode()

    update_release_version(root, current)
    assert registry_path.read_bytes() == original


@pytest.mark.parametrize(
    "version", ["", "v1", "1.2", "01.2.3", "1.02.3", "1.2.03", "1.2.3.dev1", "1\N{FULLWIDTH DIGIT TWO}.2.3"]
)
def test_release_version_rejects_noncanonical_tags_without_changes(tmp_path: Path, version: str) -> None:
    root = _version_tree(tmp_path)
    before = {relative: (root / relative).read_bytes() for relative in _VERSIONED_FILES}

    with pytest.raises(ValueError, match=r"vX\.Y\.Z"):
        update_release_version(root, version)

    assert {relative: (root / relative).read_bytes() for relative in _VERSIONED_FILES} == before


def test_release_version_preflights_lock_consistency_before_writing(tmp_path: Path) -> None:
    root = _version_tree(tmp_path)
    lock_path = root / "uv.lock"
    lock = lock_path.read_text(encoding="utf-8")
    match = _LOCKED_PROJECT_VERSION.search(lock)
    assert match is not None
    lock_path.write_text(lock[: match.start("version")] + "9.9.9" + lock[match.end("version") :], encoding="utf-8")
    before = {relative: (root / relative).read_bytes() for relative in _VERSIONED_FILES}

    with pytest.raises(RuntimeError, match="does not match"):
        update_release_version(root, "v1.2.3")

    assert {relative: (root / relative).read_bytes() for relative in _VERSIONED_FILES} == before


@pytest.mark.parametrize("location", ["server", "package"])
@pytest.mark.parametrize("invalid_version", ["99.99.99", "v0.0.1", "00.0.1", None])
def test_release_version_preflights_registry_versions_before_writing(
    tmp_path: Path, location: str, invalid_version: str | None
) -> None:
    root = _version_tree(tmp_path)
    registry_path = root / "server.json"
    registry = json.loads(registry_path.read_text(encoding="utf-8"))
    if location == "server":
        registry["version"] = invalid_version
    else:
        registry["packages"].append({**registry["packages"][0], "version": invalid_version})
    registry_path.write_text(json.dumps(registry), encoding="utf-8")
    before = {relative: (root / relative).read_bytes() for relative in _VERSIONED_FILES}

    with pytest.raises(RuntimeError, match=r"server\.json .*does not match pyproject\.toml"):
        update_release_version(root, "v1.2.3")

    assert {relative: (root / relative).read_bytes() for relative in _VERSIONED_FILES} == before


def test_release_version_rejects_duplicate_registry_keys_without_changes(tmp_path: Path) -> None:
    root = _version_tree(tmp_path)
    registry_path = root / "server.json"
    manifest = registry_path.read_text(encoding="utf-8").replace("{", '{"version":"99.99.99",', 1)
    registry_path.write_text(manifest, encoding="utf-8")
    before = {relative: (root / relative).read_bytes() for relative in _VERSIONED_FILES}

    with pytest.raises(RuntimeError, match="duplicate object keys"):
        update_release_version(root, "v1.2.3")

    assert {relative: (root / relative).read_bytes() for relative in _VERSIONED_FILES} == before
