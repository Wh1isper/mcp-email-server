"""Optional, user-initiated directory chooser on the management UI host."""

from __future__ import annotations

import asyncio
import contextlib
import importlib.util
import json
import os
import re
import sys
from dataclasses import dataclass
from typing import Literal

from mcp_email_server.application.limits import APPLICATION_LIMITS
from mcp_email_server.attachment_sources import normalize_source_directories

_PICK_TIMEOUT_SECONDS = 60.0
# Isolated Python with no site initialization: no import or executable lookup in
# the server working directory. No request data is passed to the child.
_PICK_DIRECTORY = """
import json
import os
import sys
import tkinter
from tkinter import filedialog

root = tkinter.Tk()
try:
    root.withdraw()
    directory = filedialog.askdirectory(parent=root, initialdir=os.path.expanduser("~"), mustexist=True) or ""
    if len(directory.encode("utf-8")) > int(sys.argv[1]):
        sys.exit(1)
    print(json.dumps(directory or None))
finally:
    root.destroy()
"""


@dataclass(frozen=True)
class DirectorySelection:
    status: Literal["selected", "cancelled", "unavailable", "busy"]
    path: str | None = None


def _desktop_available() -> bool:
    if not os.path.isabs(sys.executable) or not os.path.isabs(sys.base_prefix) or os.getenv("SSH_CONNECTION"):
        return False
    if sys.platform.startswith("linux"):
        # Tk uses X11 (including a local XWayland session); do not open a
        # connection to a forwarded or network display.
        if not re.fullmatch(r":\d+(?:\.\d+)?", os.getenv("DISPLAY", "")):
            return False
    elif sys.platform == "win32":
        if os.getenv("SESSIONNAME", "").casefold() == "services":
            return False
    elif sys.platform != "darwin":
        return False
    return importlib.util.find_spec("_tkinter") is not None


async def _select_directory() -> DirectorySelection:
    process: asyncio.subprocess.Process | None = None
    try:
        async with asyncio.timeout(_PICK_TIMEOUT_SECONDS):
            # Tcl/Tk can execute initialization scripts from these settings.
            env = {key: value for key, value in os.environ.items() if not key.upper().startswith(("TCL", "TK_"))}
            process = await asyncio.create_subprocess_exec(
                sys.executable,
                "-I",
                "-S",
                "-c",
                _PICK_DIRECTORY,
                str(APPLICATION_LIMITS.attachment_path_bytes),
                cwd=sys.base_prefix,
                env=env,
                stdin=asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.DEVNULL,
            )
            stdout, _ = await process.communicate()
        if process.returncode != 0:
            return DirectorySelection("unavailable")
        value = json.loads(stdout)
        if value is None:
            return DirectorySelection("cancelled")
        (path,) = normalize_source_directories([value])
        return DirectorySelection("selected", path)
    except (OSError, ValueError, NotImplementedError, TimeoutError):
        return DirectorySelection("unavailable")
    finally:
        if process is not None and process.returncode is None:
            with contextlib.suppress(ProcessLookupError):
                process.kill()
            await process.wait()


class LocalDirectoryPicker:
    """Allow one local dialog per UI process without holding application locks."""

    def __init__(self) -> None:
        self._active: asyncio.Task[DirectorySelection] | None = None
        self._closed = False

    @property
    def available(self) -> bool:
        return not self._closed and _desktop_available()

    async def choose(self) -> DirectorySelection:
        if not self.available:
            return DirectorySelection("unavailable")
        if self._active is not None:
            return DirectorySelection("busy")
        self._active = asyncio.create_task(_select_directory())
        try:
            return await self._active
        finally:
            self._active = None

    async def close(self) -> None:
        self._closed = True
        active = self._active
        if active is not None:
            active.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await active
