from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path
from unittest.mock import AsyncMock, Mock

import pytest

from mcp_email_server.web_ui import directory_picker
from mcp_email_server.web_ui.directory_picker import DirectorySelection, LocalDirectoryPicker


@pytest.mark.parametrize("result", ["chosen", "cancelled", "relative", "failed"])
@pytest.mark.asyncio
async def test_directory_picker_opens_only_its_isolated_helper_and_validates_result(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, result: str
) -> None:
    path = str(tmp_path / "export folder")
    value = {"chosen": path, "cancelled": None, "relative": "relative", "failed": path}[result]
    process = Mock(returncode=1 if result == "failed" else 0)
    process.communicate = AsyncMock(return_value=(json.dumps(value).encode(), None))
    start = AsyncMock(return_value=process)
    monkeypatch.setattr(directory_picker, "_desktop_available", lambda: True)
    monkeypatch.setattr(asyncio, "create_subprocess_exec", start)
    monkeypatch.setenv("TCL_LIBRARY", "unused test value")
    selection = await LocalDirectoryPicker().choose()
    expected = {"chosen": "selected", "cancelled": "cancelled"}.get(result, "unavailable")
    assert selection.status == expected
    assert selection.path == (path if result == "chosen" else None)
    assert start.await_args is not None
    args, kwargs = start.await_args
    assert args[:4] == (sys.executable, "-I", "-S", "-c")
    assert not any(path in argument for argument in args)
    assert kwargs["cwd"] == sys.base_prefix
    assert "TCL_LIBRARY" not in kwargs["env"]


@pytest.mark.asyncio
async def test_directory_picker_does_not_launch_in_a_headless_session(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(directory_picker, "_desktop_available", lambda: False)
    start = AsyncMock()
    monkeypatch.setattr(asyncio, "create_subprocess_exec", start)
    assert await LocalDirectoryPicker().choose() == DirectorySelection("unavailable")
    start.assert_not_awaited()


@pytest.mark.parametrize("during", ["timeout", "shutdown", "disconnect"])
@pytest.mark.asyncio
async def test_picker_limits_concurrency_and_reaps_abandoned_child(
    monkeypatch: pytest.MonkeyPatch, during: str
) -> None:
    monkeypatch.setattr(directory_picker, "_desktop_available", lambda: True)
    if during == "timeout":
        monkeypatch.setattr(directory_picker, "_PICK_TIMEOUT_SECONDS", 0.05)
    picking = asyncio.Event()

    async def wait_for_choice() -> None:
        picking.set()
        await asyncio.Future()

    process = Mock(returncode=None)
    process.communicate = wait_for_choice
    process.wait = AsyncMock()
    start = AsyncMock(return_value=process)
    monkeypatch.setattr(asyncio, "create_subprocess_exec", start)
    picker = LocalDirectoryPicker()
    task = asyncio.create_task(picker.choose())
    await picking.wait()
    assert await picker.choose() == DirectorySelection("busy")
    if during == "timeout":
        assert await task == DirectorySelection("unavailable")
    else:
        if during == "shutdown":
            await picker.close()
            assert await picker.choose() == DirectorySelection("unavailable")
        else:
            task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    start.assert_awaited_once()
    process.kill.assert_called_once()
    process.wait.assert_awaited_once()
