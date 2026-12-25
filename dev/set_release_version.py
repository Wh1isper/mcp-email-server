from __future__ import annotations

import argparse
import json
import re
from collections.abc import Iterator
from pathlib import Path

_VERSION = re.compile(r"(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)")
_PROJECT_VERSION = re.compile(r'^version = "(?P<version>[^"]+)"$', re.MULTILINE)
_LOCKED_PROJECT_VERSION = re.compile(
    r'(?m)^(?P<prefix>\[\[package\]\]\nname = "mcp-email-server"\nversion = ")'
    r'(?P<version>[^"]+)'
    r'(?P<suffix>"\nsource = \{ editable = "\." \})$'
)
_VERSIONED_FILES = (Path("pyproject.toml"), Path("uv.lock"), Path("server.json"))


def _normalize_version(value: str) -> str:
    version = value.removeprefix("v")
    if _VERSION.fullmatch(version) is None:
        raise ValueError("Release version must use vX.Y.Z or X.Y.Z with canonical non-negative integers")
    return version


def _unique_json_object(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result = dict(pairs)
    if len(result) != len(pairs):
        raise RuntimeError("server.json contains duplicate object keys")
    return result


def _skip_json_whitespace(text: str, offset: int) -> int:
    while offset < len(text) and text[offset] in " \t\r\n":
        offset += 1
    return offset


def _json_value_spans(text: str, start: int) -> Iterator[tuple[str | None, tuple[int, int]]]:
    """Yield direct value spans in a validated container, with keys for object members."""
    decoder = json.JSONDecoder()
    is_object = text[start] == "{"
    closer = "}" if is_object else "]"
    offset = _skip_json_whitespace(text, start + 1)
    while text[offset] != closer:
        key = None
        if is_object:
            key, key_end = decoder.raw_decode(text, offset)
            colon = _skip_json_whitespace(text, key_end)
            offset = _skip_json_whitespace(text, colon + 1)
        _, end = decoder.raw_decode(text, offset)
        yield key, (offset, end)
        offset = _skip_json_whitespace(text, end)
        if text[offset] == closer:
            break
        offset = _skip_json_whitespace(text, offset + 1)


def _stamp_registry_manifest(manifest: str, current: str, version: str) -> str:
    """Change only the Registry version tokens, keeping the checked-in JSON formatting."""
    registry = json.loads(manifest, object_pairs_hook=_unique_json_object)
    if not isinstance(registry, dict) or registry.get("version") != current:
        raise RuntimeError("server.json version does not match pyproject.toml")
    packages = registry.get("packages")
    if not isinstance(packages, list) or not packages:
        raise RuntimeError("server.json must contain at least one package")
    for index, package in enumerate(packages):
        if not isinstance(package, dict) or package.get("version") != current:
            raise RuntimeError(f"server.json packages[{index}] version does not match pyproject.toml")

    root_spans = dict(_json_value_spans(manifest, _skip_json_whitespace(manifest, 0)))
    packages_start, _ = root_spans["packages"]
    version_spans = [root_spans["version"]]
    for _, (package_start, _) in _json_value_spans(manifest, packages_start):
        version_spans.append(dict(_json_value_spans(manifest, package_start))["version"])

    replacement = json.dumps(version, ensure_ascii=False)
    updated = manifest
    for start, end in sorted(version_spans, reverse=True):
        updated = updated[:start] + replacement + updated[end:]

    registry["version"] = version
    for package in packages:
        package["version"] = version
    if json.loads(updated, object_pairs_hook=_unique_json_object) != registry:
        raise RuntimeError("server.json stamping changed unexpected fields")
    return updated


def update_release_version(root: Path, release: str) -> str:
    """Preflight and stamp application and Registry metadata without changing plugin versions."""

    version = _normalize_version(release)
    project_path, lock_path, registry_path = (root / relative for relative in _VERSIONED_FILES)
    project = project_path.read_text(encoding="utf-8")
    lock = lock_path.read_text(encoding="utf-8")

    project_matches = list(_PROJECT_VERSION.finditer(project))
    lock_matches = list(_LOCKED_PROJECT_VERSION.finditer(lock))
    if len(project_matches) != 1:
        raise RuntimeError("pyproject.toml has no unambiguous project version")
    if len(lock_matches) != 1:
        raise RuntimeError("uv.lock has no unambiguous editable mcp-email-server package version")
    (project_match,) = project_matches
    (lock_match,) = lock_matches

    current = project_match["version"]
    locked = lock_match["version"]
    if _VERSION.fullmatch(current) is None:
        raise RuntimeError("The current project version is not canonical X.Y.Z")
    if locked != current:
        raise RuntimeError("uv.lock project version does not match pyproject.toml")

    updated_project = project[: project_match.start("version")] + version + project[project_match.end("version") :]
    updated_lock = lock[: lock_match.start("version")] + version + lock[lock_match.end("version") :]
    updated_registry = _stamp_registry_manifest(registry_path.read_bytes().decode("utf-8"), current, version)

    project_path.write_text(updated_project, encoding="utf-8")
    lock_path.write_text(updated_lock, encoding="utf-8")
    registry_path.write_bytes(updated_registry.encode("utf-8"))
    return version


def main() -> None:
    parser = argparse.ArgumentParser(description="Stamp application release metadata without changing the plugin.")
    parser.add_argument("version", help="Release version in vX.Y.Z or X.Y.Z form.")
    arguments = parser.parse_args()
    repository = Path(__file__).resolve().parents[1]
    version = update_release_version(repository, arguments.version)
    print(version)


if __name__ == "__main__":
    main()
