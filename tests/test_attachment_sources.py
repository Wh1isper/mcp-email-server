import os
import sys
import tempfile
from pathlib import Path
from unittest.mock import Mock

import pytest

from mcp_email_server import attachment_sources as sources
from mcp_email_server.attachment_sources import AttachmentSourcePolicy, LoadedAttachment, load_local_attachments


def test_relative_attachment_path_uses_one_root_or_unrestricted_server_cwd(tmp_path, monkeypatch):
    staging = tmp_path / "mail staging"
    staging.mkdir()
    path = staging / "résumé.pdf"
    path.write_bytes(b"content")
    monkeypatch.chdir(staging)
    expected = (LoadedAttachment(path.name, b"content"),)
    assert load_local_attachments([path.name]) == expected
    policy = AttachmentSourcePolicy("restricted", (str(staging), str(staging)))
    assert load_local_attachments([path.name], policy) == expected
    assert load_local_attachments([str(path)], policy) == expected


def test_source_policy_intersection_and_no_filesystem_probe_on_denial(tmp_path, monkeypatch):
    root = tmp_path / "staging"
    child = root / "ops"
    sibling = tmp_path / "staging-other"
    # Fail loudly rather than relying on whether the paths happen to exist.
    read = Mock(side_effect=AssertionError("Attachment read must not start"))
    monkeypatch.setattr(sources, "_read_posix_file", read)
    monkeypatch.setattr(sources, "read_attachment_source", read)
    with pytest.raises(PermissionError, match="absolute path"):
        load_local_attachments(["file.txt"], AttachmentSourcePolicy("restricted", (str(root), str(child))))
    policy = AttachmentSourcePolicy("restricted", (str(root),), (str(child), str(sibling)))
    assert policy.resolve("file.txt") == Path(sources.normalize_source_directories([str(child)])[0]) / "file.txt"
    for candidate in (str(root / "too-broad.txt"), str(sibling / "outside.txt"), str(child)):
        with pytest.raises(PermissionError, match="outside"):
            load_local_attachments([candidate], policy)
    with pytest.raises(ValueError, match="parent traversal"):
        load_local_attachments(["../too-broad.txt"], policy)
    for denied in (
        AttachmentSourcePolicy("disabled", (), (str(child),)),
        AttachmentSourcePolicy("restricted", (str(sibling),), (str(child),)),
        AttachmentSourcePolicy("unrestricted", (), ()),
    ):
        assert load_local_attachments([], denied) == ()
        with pytest.raises(PermissionError, match="disabled"):
            load_local_attachments(["file.txt"], denied)
    read.assert_not_called()


def test_configured_source_roots_fail_closed_for_missing_relative_or_empty_roots(tmp_path):
    with pytest.raises(ValueError, match="requires at least one"):
        AttachmentSourcePolicy("restricted")
    with pytest.raises(ValueError, match="absolute"):
        AttachmentSourcePolicy("restricted", ("relative",))
    with pytest.raises(ValueError, match="cannot specify"):
        AttachmentSourcePolicy("unrestricted", (str(tmp_path),))
    with pytest.raises(PermissionError, match="outside"):
        load_local_attachments(
            [str(tmp_path / "available")], AttachmentSourcePolicy("restricted", (str(tmp_path / "missing"),))
        )


def test_many_source_roots_deduplicate_and_read_from_the_last_account_directory(tmp_path):
    global_roots = tuple(str(tmp_path / f"folder-{index:02d}") for index in range(24))
    account_roots = tuple(str(Path(root) / "outbound") for root in global_roots)
    last = Path(account_roots[-1])
    last.mkdir(parents=True)
    source = last / "report.bin"
    source.write_bytes(b"tail directory")
    policy = AttachmentSourcePolicy("restricted", global_roots + global_roots, account_roots + account_roots)

    assert policy.directories == sources.normalize_source_directories(global_roots)
    assert policy.account_directories == sources.normalize_source_directories(account_roots)
    assert len(policy.directories) == 24
    assert load_local_attachments([str(source)], policy) == (LoadedAttachment(source.name, b"tail directory"),)
    with pytest.raises(PermissionError, match="absolute path"):
        policy.resolve(source.name)
    with pytest.raises(PermissionError, match="outside"):
        policy.resolve(str(last.with_name("outbound-other") / source.name))


@pytest.mark.skipif(os.name != "posix", reason="Requires POSIX symlinks and FIFO")
def test_posix_source_rejects_links_and_nonregular_file(tmp_path):
    root = tmp_path / "staging"
    root.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "file").write_bytes(b"private")
    (root / "parent").symlink_to(outside, target_is_directory=True)
    (root / "leaf").symlink_to(outside / "file")
    (root / "hard-link").hardlink_to(outside / "file")
    os.mkfifo(root / "pipe")
    policy = AttachmentSourcePolicy("restricted", (str(root),))
    with pytest.raises(PermissionError, match="opened safely"):
        load_local_attachments(["parent/file"], policy)
    for filename in ("leaf", "pipe"):
        with pytest.raises(ValueError, match="not a file"):
            load_local_attachments([filename], policy)
    with pytest.raises(PermissionError, match="opened safely"):
        load_local_attachments(["hard-link"], policy)


@pytest.mark.skipif(os.name != "posix", reason="Requires POSIX directory descriptors")
def test_posix_pinned_ancestor_cannot_redirect_open_file(tmp_path, monkeypatch):
    root = tmp_path / "staging"
    directory = root / "child"
    directory.mkdir(parents=True)
    (directory / "file").write_bytes(b"authorized bytes")
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "file").write_bytes(b"outside bytes")
    original = os.open

    def replace_ancestor(path, flags, *args, **kwargs):
        result = original(path, flags, *args, **kwargs)
        if path == "child" and kwargs.get("dir_fd") is not None:
            directory.rename(root / "moved")
            directory.symlink_to(outside, target_is_directory=True)
        return result

    with monkeypatch.context() as scoped:
        scoped.setattr(os, "open", replace_ancestor)
        result = load_local_attachments(["child/file"], AttachmentSourcePolicy("restricted", (str(root),)))
    assert result == (LoadedAttachment("file", b"authorized bytes"),)


@pytest.mark.skipif(os.name != "posix", reason="Requires POSIX directory descriptors")
def test_posix_leaf_replacement_before_open_fails_identity_check(tmp_path, monkeypatch):
    source = tmp_path / "source.txt"
    source.write_bytes(b"inside")
    replacement = tmp_path / "replacement.txt"
    replacement.write_bytes(b"outside")
    original = os.open

    def replace_leaf(path, flags, *args, **kwargs):
        if path == source.name and kwargs.get("dir_fd") is not None:
            replacement.replace(source)
        return original(path, flags, *args, **kwargs)

    with monkeypatch.context() as scoped, pytest.raises(PermissionError, match="opened safely"):
        scoped.setattr(os, "open", replace_leaf)
        load_local_attachments([str(source)])


@pytest.mark.skipif(sys.platform != "darwin", reason="Requires the native macOS /tmp alias")
def test_macos_standard_tmp_alias_and_canonical_path_share_the_same_root():
    with tempfile.TemporaryDirectory(dir="/tmp") as directory:
        root = Path(directory)
        filename = root / "source.txt"
        filename.write_bytes(b"ephemeral data")
        policy = AttachmentSourcePolicy("restricted", (str(root),))
        assert load_local_attachments([str(filename.resolve())], policy) == (
            LoadedAttachment(filename.name, b"ephemeral data"),
        )
        assert load_local_attachments([filename.name], policy)[0].content == b"ephemeral data"
