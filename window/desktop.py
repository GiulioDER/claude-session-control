"""Where the bar meets the operating system.

Finding the Claude window and its bounds, keeping the bar above it, allowing one bar at a
time, and reading the title bar's colour. Windows is tested on a real desktop; macOS is
experimental and has only been run against recorded System Events answers.
"""

from __future__ import annotations

import functools
import json
import math
import os
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Protocol


@dataclass(frozen=True)
class Rect:
    left: int
    top: int
    right: int
    bottom: int


ERROR_ALREADY_EXISTS = 183
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
DWMWA_EXTENDED_FRAME_BOUNDS = 9
GA_ROOT = 2
GWLP_HWNDPARENT = -8
GW_HWNDNEXT = 2
Z_ORDER_WALK_LIMIT = 2000
DELETE = 0x00010000
FILE_SHARE_ALL = 0x7
OPEN_EXISTING = 3
FILE_RENAME_INFO_EX = 22
RENAME_REPLACE_POSIX = 0x1 | 0x2
SRCCOPY = 0x00CC0020
# background() compares the colour this far left of the bar with the one 6 px left of it.
PROBE_FAR = 40
PROBE_NEAR = 6


class Desktop(Protocol):
    """What the bar uses of the operating system; WindowsDesktop and MacDesktop both provide it."""

    font_family: str
    right_gap: int
    top_offset: int

    def prepare(self) -> None: ...
    def lock(self, folder: Path) -> bool: ...
    def find_claude(self): ...
    def is_alive(self, handle) -> bool: ...
    def is_hidden(self, handle) -> bool: ...
    def bounds(self, handle) -> Rect: ...
    def attach(self, widget, handle) -> None: ...
    def background(self, left: int, y: int) -> str | None: ...
    def chime(self) -> None: ...
    def covered_app(self, widget, handle) -> str | None: ...


@functools.cache
def rename_kernel32():
    """kernel32 with the two calls replace() makes, bound once per process."""
    import ctypes
    import ctypes.wintypes as wt

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateFileW.restype = wt.HANDLE
    kernel32.CreateFileW.argtypes = [wt.LPCWSTR, wt.DWORD, wt.DWORD, ctypes.c_void_p, wt.DWORD, wt.DWORD, wt.HANDLE]
    kernel32.SetFileInformationByHandle.argtypes = [wt.HANDLE, ctypes.c_int, ctypes.c_void_p, wt.DWORD]
    kernel32.CloseHandle.argtypes = [wt.HANDLE]
    return kernel32


def replace(src: Path, dst: Path) -> None:
    """Rename src over dst atomically, also while another process has dst open.

    On Windows os.replace refuses a destination another process is reading (the mod reads
    command.json every second and bar.json every poll); the POSIX-semantics rename of
    Windows 10 1607 and later replaces it, the reader keeping the old file.
    """
    if sys.platform != "win32":
        os.replace(src, dst)
        return
    import ctypes
    import ctypes.wintypes as wt

    kernel32 = rename_kernel32()
    name = os.path.abspath(dst).encode("utf-16-le")

    class RenameInfo(ctypes.Structure):
        _fields_ = [("flags", wt.ULONG), ("root", wt.HANDLE), ("length", wt.DWORD), ("name", ctypes.c_byte * (len(name) + 2))]

    info = RenameInfo(RENAME_REPLACE_POSIX, None, len(name))
    ctypes.memmove(info.name, name, len(name))
    handle = kernel32.CreateFileW(str(src), DELETE, FILE_SHARE_ALL, None, OPEN_EXISTING, 0, None)
    if handle == wt.HANDLE(-1).value:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        if not kernel32.SetFileInformationByHandle(handle, FILE_RENAME_INFO_EX, ctypes.byref(info), ctypes.sizeof(info)):
            raise ctypes.WinError(ctypes.get_last_error())
    finally:
        kernel32.CloseHandle(handle)


class WindowsDesktop:
    font_family = "Segoe UI"
    right_gap = 352
    top_offset = 8

    def __init__(self) -> None:
        import ctypes
        import ctypes.wintypes as wt

        self.ctypes, self.wt = ctypes, wt
        self.user32 = ctypes.windll.user32
        self.kernel32 = ctypes.windll.kernel32
        self.dwmapi = ctypes.windll.dwmapi
        self.user32.SetWindowLongPtrW.restype = ctypes.c_ssize_t
        self.user32.SetWindowLongPtrW.argtypes = [wt.HWND, ctypes.c_int, ctypes.c_ssize_t]
        self.user32.GetWindowLongPtrW.restype = ctypes.c_ssize_t
        self.user32.GetWindowLongPtrW.argtypes = [wt.HWND, ctypes.c_int]
        self.user32.GetAncestor.restype = wt.HWND
        self.user32.GetWindow.restype = wt.HWND
        self.user32.GetWindow.argtypes = [wt.HWND, ctypes.c_uint]
        self.user32.GetForegroundWindow.restype = wt.HWND
        self.user32.GetAncestor.argtypes = [wt.HWND, ctypes.c_uint]
        self.user32.GetDC.restype = wt.HDC
        self.user32.ReleaseDC.argtypes = [wt.HWND, wt.HDC]
        self.gdi32 = ctypes.windll.gdi32
        self.gdi32.CreateCompatibleDC.restype = wt.HDC
        self.gdi32.CreateCompatibleDC.argtypes = [wt.HDC]
        self.gdi32.CreateCompatibleBitmap.restype = wt.HBITMAP
        self.gdi32.CreateCompatibleBitmap.argtypes = [wt.HDC, ctypes.c_int, ctypes.c_int]
        self.gdi32.SelectObject.restype = wt.HGDIOBJ
        self.gdi32.SelectObject.argtypes = [wt.HDC, wt.HGDIOBJ]
        self.gdi32.BitBlt.argtypes = [wt.HDC, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wt.HDC, ctypes.c_int, ctypes.c_int, wt.DWORD]
        self.gdi32.GetPixel.argtypes = [wt.HDC, ctypes.c_int, ctypes.c_int]
        self.gdi32.DeleteObject.argtypes = [wt.HGDIOBJ]
        self.gdi32.DeleteDC.argtypes = [wt.HDC]

    def prepare(self) -> None:
        try:
            self.ctypes.windll.shcore.SetProcessDpiAwareness(2)
        except OSError:
            self.user32.SetProcessDPIAware()

    def lock(self, folder: Path) -> bool:
        self.kernel32.CreateMutexW(None, False, "Local\\claude-session-control-bar")
        return self.kernel32.GetLastError() != ERROR_ALREADY_EXISTS

    def process_exe(self, hwnd: int) -> str:
        ctypes, wt = self.ctypes, self.wt
        pid = wt.DWORD()
        self.user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        handle = self.kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid.value)
        if not handle:
            return ""
        try:
            size = wt.DWORD(1024)
            buf = ctypes.create_unicode_buffer(size.value)
            if not self.kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)):
                return ""
            return buf.value
        finally:
            self.kernel32.CloseHandle(handle)

    def find_claude(self) -> int | None:
        ctypes, wt, user32 = self.ctypes, self.wt, self.user32
        found: list[int] = []

        @ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
        def visit(hwnd: int, _: int) -> bool:
            if not user32.IsWindowVisible(hwnd):
                return True
            title = ctypes.create_unicode_buffer(64)
            user32.GetWindowTextW(hwnd, title, 64)
            if title.value == "Claude" and Path(self.process_exe(hwnd)).name.lower() == "claude.exe":
                found.append(hwnd)
                return False
            return True

        user32.EnumWindows(visit, 0)
        return found[0] if found else None

    def is_alive(self, handle: int) -> bool:
        return bool(self.user32.IsWindow(handle))

    def is_hidden(self, handle: int) -> bool:
        return bool(self.user32.IsIconic(handle))

    def bounds(self, handle: int) -> Rect:
        rect = self.wt.RECT()
        self.dwmapi.DwmGetWindowAttribute(
            self.wt.HWND(handle), DWMWA_EXTENDED_FRAME_BOUNDS, self.ctypes.byref(rect), self.ctypes.sizeof(rect)
        )
        return Rect(rect.left, rect.top, rect.right, rect.bottom)

    def attach(self, widget, handle: int) -> None:
        """Make the Claude window the bar's owner: it stays above Claude and hides with it."""
        hwnd = self.user32.GetAncestor(widget.winfo_id(), GA_ROOT) or 0
        if self.user32.GetWindowLongPtrW(hwnd, GWLP_HWNDPARENT) != handle:
            self.user32.SetWindowLongPtrW(hwnd, GWLP_HWNDPARENT, handle)

    def covered_app(self, widget, handle: int) -> str | None:
        """The program of the window in front, when the bar is drawn above it and it is not Claude.

        The bar is owned by the Claude window, so another app in front should cover it; a name
        here is the flicker seen on 2026-11-30, written to bar.log so its cause can be found.
        """
        user32 = self.user32
        bar = user32.GetAncestor(widget.winfo_id(), GA_ROOT) or 0
        front = user32.GetForegroundWindow()
        if not bar or not front or front in (bar, handle):
            return None
        pids = []
        for hwnd in (front, bar, handle):
            pid = self.wt.DWORD()
            user32.GetWindowThreadProcessId(hwnd, self.ctypes.byref(pid))
            pids.append(pid.value)
        if pids[0] in (pids[1], pids[2]):
            return None
        below = user32.GetWindow(bar, GW_HWNDNEXT)
        for _ in range(Z_ORDER_WALK_LIMIT):
            if not below:
                return None
            if below == front:
                return Path(self.process_exe(front)).name or "an unknown app"
            below = user32.GetWindow(below, GW_HWNDNEXT)
        return None

    def background(self, left: int, y: int) -> str | None:
        """The title bar's colour just left of the bar; two points must agree.

        Both points come from one copy of the screen strip between them: each screen read
        waits about one compositor frame (GetPixel on the screen took 16.7 ms here), while
        reading the copy is immediate (measured 2026-11-30: 33.6 ms for two screen reads,
        16.4 ms for one strip copy).
        """
        gdi, width = self.gdi32, PROBE_FAR - PROBE_NEAR + 1
        screen = self.user32.GetDC(0)
        memory = gdi.CreateCompatibleDC(screen)
        bitmap = gdi.CreateCompatibleBitmap(screen, width, 1)
        previous = gdi.SelectObject(memory, bitmap)
        try:
            gdi.BitBlt(memory, 0, 0, width, 1, screen, left - PROBE_FAR, y, SRCCOPY)
            far, near = gdi.GetPixel(memory, 0, 0), gdi.GetPixel(memory, width - 1, 0)
        finally:
            gdi.SelectObject(memory, previous)
            gdi.DeleteObject(bitmap)
            gdi.DeleteDC(memory)
            self.user32.ReleaseDC(0, screen)
        return colour_hex(near) if near == far else None

    def chime(self) -> None:
        """The system's own notification sound, played without holding up the bar."""
        import winsound  # Windows only: the module does not exist on macOS

        winsound.PlaySound("SystemAsterisk", winsound.SND_ALIAS | winsound.SND_ASYNC)


def colour_hex(value: int) -> str:
    """A COLORREF (0x00bbggrr) as #rrggbb."""
    return f"#{value & 0xFF:02x}{(value >> 8) & 0xFF:02x}{(value >> 16) & 0xFF:02x}"


Runner = Callable[[list[str]], str]


def run_command(argv: list[str]) -> str:
    """The command's output, or "" when it cannot run or does not answer in 5 s (read as no window)."""
    try:
        return subprocess.run(argv, capture_output=True, text=True, timeout=5).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""


MAC_WINDOW_SCRIPT = """
tell application "System Events"
    set frontName to name of first application process whose frontmost is true
    if not (exists process "Claude") then return "none|" & frontName
    tell process "Claude"
        if (count of windows) is 0 then return "none|" & frontName
        set {x, y} to position of front window
        set {w, h} to size of front window
    end tell
end tell
return "window|" & frontName & "|" & x & "|" & y & "|" & w & "|" & h
"""

# The bar's own process is frontmost while it is being clicked; that must not hide it.
MAC_SHOWN_WITH = {"Claude", "Python", "python3", "Python3"}


MAC_CHIME = "/System/Library/Sounds/Glass.aiff"

class MacDesktop:
    font_family = "Helvetica Neue"
    right_gap = 160
    top_offset = 4

    def __init__(self, run: Runner = run_command, now: Callable[[], float] = time.monotonic) -> None:
        self.run = run
        self.now = now
        self.state: tuple[str, Rect | None] = ("", None)
        self.state_at = -1.0
        self.appearance: str | None = None
        self.appearance_at = -1.0
        self.lock_file = None

    def prepare(self) -> None:
        return None

    def lock(self, folder: Path) -> bool:
        import fcntl

        self.lock_file = open(folder / "bar.lock", "w")
        try:
            fcntl.flock(self.lock_file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            return False
        return True

    def read_window(self) -> tuple[str, Rect | None]:
        if self.now() - self.state_at < 0.5:
            return self.state
        self.state_at = self.now()
        parts = self.run(["osascript", "-e", MAC_WINDOW_SCRIPT]).split("|")
        if len(parts) == 6 and parts[0] == "window":
            try:
                x, y, w, h = (int(float(v)) for v in parts[2:])
                self.state = (parts[1], Rect(x, y, x + w, y + h))
            except ValueError:
                self.state = (parts[1], None)
        else:
            self.state = (parts[1] if len(parts) > 1 else "", None)
        return self.state

    def find_claude(self) -> str | None:
        return "claude" if self.read_window()[1] is not None else None

    def is_alive(self, handle: str) -> bool:
        return self.read_window()[1] is not None

    def is_hidden(self, handle: str) -> bool:
        return self.read_window()[0] not in MAC_SHOWN_WITH

    def bounds(self, handle: str) -> Rect:
        rect = self.read_window()[1]
        return rect if rect is not None else Rect(0, 0, 0, 0)

    def attach(self, widget, handle: str) -> None:
        """macOS has no owner windows across apps: float while Claude is in front."""
        widget.attributes("-topmost", True)

    def covered_app(self, widget, handle: str) -> str | None:
        """Never on macOS: the bar is withdrawn whenever an app other than Claude is in front."""
        return None

    def background(self, left: int, y: int) -> str | None:
        if self.now() - self.appearance_at >= 5.0:
            self.appearance_at = self.now()
            dark = self.run(["defaults", "read", "-g", "AppleInterfaceStyle"]) == "Dark"
            self.appearance = "#262624" if dark else "#efeeea"
        return self.appearance

    def chime(self) -> None:
        """A system sound, played by afplay in its own process so the bar does not wait for it."""
        subprocess.Popen(["afplay", MAC_CHIME], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def choose_desktop() -> Desktop:
    if sys.platform == "win32":
        return WindowsDesktop()
    if sys.platform == "darwin":
        return MacDesktop()
    raise SystemExit(f"SessionControl's bar supports Windows and macOS, not {sys.platform}")


def config_flag(folder: Path, key: str, default: bool) -> bool:
    """A switch from config.json (sound); anything but true or false keeps the default."""
    try:
        config = json.loads((folder / "config.json").read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return default
    value = config.get(key) if isinstance(config, dict) else None
    return value if isinstance(value, bool) else default


def config_number(folder: Path, key: str, default: int) -> int:
    """A placement override from config.json (barRight, barTop), for title bars this does not know."""
    try:
        config = json.loads((folder / "config.json").read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return default
    value = config.get(key) if isinstance(config, dict) else None
    if not isinstance(value, (int, float)):
        return default
    try:
        number = float(value)
    except OverflowError:
        return default
    return int(value) if math.isfinite(number) else default

