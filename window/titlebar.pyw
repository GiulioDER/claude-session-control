"""Session control bar: docks into the Claude desktop app's title bar.

Started by the session-control mod with one argument, the bridge folder. The mod writes
status.json there every poll; this window writes command.json when a button is pressed.
Standard library only. The operating system's side lives in desktop.py.
"""

from __future__ import annotations

import json
import os
import sys
import threading
import time
import tkinter as tk
import uuid
from pathlib import Path
from tkinter import font as tkfont

# Before the sibling imports: on Python 3.8 importing activity already raises TypeError.
if sys.version_info < (3, 11):
    print(f"SessionControl's bar needs Python 3.11 or newer, not {sys.version_info[0]}.{sys.version_info[1]}", file=sys.stderr)
    sys.exit(2)

import activity  # noqa: E402 the version check above must run before this import
from desktop import Desktop, choose_desktop, config_flag, config_number, replace  # noqa: E402 as above

BG = "#191919"
BORDER = "#303030"
HOVER = "#2a2a2a"
TEXT = "#e8e6e3"
MUTED = "#9b9a97"
ACCENT = "#d97757"
DANGER = "#c9483f"
OK = "#5fa86a"
IDLE = "#6b6b6b"
WARN = "#d9a557"
ASKING = "#6a9fd8"

BAR_HEIGHT = 32
MIN_LEFT_GAP = 560
OFFLINE_SECONDS = 15.0
TICK_MS = 300
CONFIRM_SECONDS = 10.0
HEARTBEAT_SECONDS = 1.0
# The mod drops a command older than this (COMMAND_TTL_MS in hooks/register.tsx).
COMMAND_TTL_SECONDS = 15.0
SCAN_SECONDS = 3.0
EXIT_AFTER_SECONDS = 15.0
LOG_LIMIT_BYTES = 200_000
TITLE_WIDTH = 360
# What each waiting reason from activity.py and the mod reads as in the list.
REASONS = {"question": "question", "plan": "plan to approve", "permission": "permission",
           "wrap-up": "next step", "reply": "question in reply", "stuck": "stuck: queue not moving"}

def read_status(path: Path) -> dict | None:
    try:
        status = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return status if isinstance(status, dict) else None


def lifecycle(folder: Path, event: str) -> None:
    path = folder / "bar.log"
    if path.exists() and path.stat().st_size > LOG_LIMIT_BYTES:
        path.write_text("", encoding="utf-8")
    stamp = time.strftime("%Y-%m-%d %H:%M:%S")
    with path.open("a", encoding="utf-8") as log:
        log.write(f"{stamp} pid {os.getpid()} {event}\n")


def write_json(path: Path, value: dict) -> None:
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(value), encoding="utf-8")
    replace(tmp, path)


def scan_forever(folder: Path) -> None:
    roots = activity.default_roots()
    while True:
        try:
            write_json(folder / "activity.json", activity.report(roots, time.time(), folder, config_number(folder, "waitingHours", activity.WAIT_HOURS)))
        except Exception as err:  # noqa: BLE001 a failed scan must not end the thread; the next one retries
            print(f"activity scan failed: {err}", file=sys.stderr, flush=True)
        time.sleep(SCAN_SECONDS)


def waited(seconds: float) -> str:
    """How long a session has waited, short enough for the bar: 40s, 4m, 1h 05m, 2d 3h."""
    s = max(0, int(seconds))
    if s < 60:
        return f"{s}s"
    if s < 3600:
        return f"{s // 60}m"
    if s < 86400:
        return f"{s // 3600}h {s % 3600 // 60:02d}m"
    return f"{s // 86400}d {s % 86400 // 3600}h"


def write_command(folder: Path, action: str) -> str:
    command_id = uuid.uuid4().hex
    write_json(folder / "command.json", {"id": command_id, "action": action, "at": int(time.time() * 1000)})
    return command_id


def blend(top: str, bottom: str, t: float) -> str:
    a = [int(top[i : i + 2], 16) for i in (1, 3, 5)]
    b = [int(bottom[i : i + 2], 16) for i in (1, 3, 5)]
    return "#" + "".join(f"{round(x + (y - x) * t):02x}" for x, y in zip(a, b))


def rgb(color: str) -> tuple[int, int, int]:
    return int(color[1:3], 16), int(color[3:5], 16), int(color[5:7], 16)


# Cassette deck key finishes in the app's own greys: (key top, key bottom, top edge, symbol).
GRAPHITE = ("#3a3a39", "#262625", "#4d4d4b", TEXT)
GRAPHITE_HOVER = ("#454543", "#2d2d2c", "#5c5c59", "#ffffff")
LIGHT_MUTED = "#5f5e5b"
LIGHT_TEXT = "#1f1e1d"
LIGHT_BORDER = "#c9c8c4"
BG_SAMPLE_SECONDS = 2.0
KEY_WIDTH = 34
KEY_HEIGHT = 24
KEY_DEPTH = 2
KEY_GAP = 5
KEY_RADIUS = 3.0
DOT_SIZE = 10
SUPERSAMPLE = 4

# Fixed layout in base pixels: the window never changes size, so nothing moves under the pointer.
TEXT_LEFT = 8
TEXT_WIDTH = 190
TEXT_RIGHT = TEXT_LEFT + TEXT_WIDTH
HEAD_RIGHT = TEXT_RIGHT + 12
DOT_LEFT = HEAD_RIGHT + 2
KEYS_LEFT = DOT_LEFT + DOT_SIZE + 8
BAR_WIDTH = KEYS_LEFT + 3 * KEY_WIDTH + 2 * KEY_GAP + 8


def in_round_rect(x: float, y: float, x0: float, y0: float, x1: float, y1: float, r: float) -> bool:
    if not (x0 <= x <= x1 and y0 <= y <= y1):
        return False
    cx = x0 + r if x < x0 + r else (x1 - r if x > x1 - r else x)
    cy = y0 + r if y < y0 + r else (y1 - r if y > y1 - r else y)
    return (x - cx) ** 2 + (y - cy) ** 2 <= r * r


def in_triangle(x: float, y: float, a, b, c) -> bool:
    def side(p, q):
        return (x - q[0]) * (p[1] - q[1]) - (p[0] - q[0]) * (y - q[1])

    d1, d2, d3 = side(a, b), side(b, c), side(c, a)
    return not ((d1 < 0 or d2 < 0 or d3 < 0) and (d1 > 0 or d2 > 0 or d3 > 0))


def raster(width: float, height: float, sample) -> tk.PhotoImage:
    """Draw a sample(x, y) -> (r, g, b) function, averaged over a supersample grid."""
    w, h, n = round(width), round(height), SUPERSAMPLE
    image = tk.PhotoImage(width=w, height=h)
    rows = []
    for j in range(h):
        row = []
        for i in range(w):
            r = g = b = 0
            for sy in range(n):
                y = j + (sy + 0.5) / n
                for sx in range(n):
                    pr, pg, pb = sample(i + (sx + 0.5) / n, y)
                    r, g, b = r + pr, g + pg, b + pb
            k = n * n
            row.append(f"#{r // k:02x}{g // k:02x}{b // k:02x}")
        rows.append("{" + " ".join(row) + "}")
    image.put(" ".join(rows))
    return image


def key_image(symbol: str, colors: tuple[str, str, str, str], sunk: bool, bg: str) -> tk.PhotoImage:
    top_color, bottom_color, edge, ink = colors
    top_rgb, bottom_rgb = rgb(top_color), rgb(bottom_color)
    edge_rgb, ink_rgb = rgb(edge), rgb(ink)
    outline_rgb = rgb(blend(bottom_color, bg, 0.55))
    bg_rgb, shadow_rgb = rgb(bg), rgb(blend(bg, "#000000", 0.45))
    top = KEY_DEPTH if sunk else 0.0
    bottom = top + KEY_HEIGHT
    cx, cy = KEY_WIDTH / 2, top + KEY_HEIGHT / 2 + 0.5

    def in_symbol(x: float, y: float) -> bool:
        if symbol == "play":
            return in_triangle(x, y, (cx - 3.5, cy - 6), (cx - 3.5, cy + 6), (cx + 6.5, cy))
        if symbol == "pause":
            return cy - 5.5 <= y <= cy + 5.5 and (cx - 5 <= x <= cx - 1.5 or cx + 1.5 <= x <= cx + 5)
        return in_round_rect(x, y, cx - 5.5, cy - 5.5, cx + 5.5, cy + 5.5, 1.2)

    def sample(x: float, y: float) -> tuple[int, int, int]:
        if in_round_rect(x, y, 0, top, KEY_WIDTH, bottom, KEY_RADIUS):
            if in_symbol(x, y):
                return ink_rgb
            if min(x, KEY_WIDTH - x, y - top, bottom - y) < 0.9:
                return outline_rgb
            if y - top < 2.0:
                return edge_rgb
            t = (y - top) / KEY_HEIGHT
            return tuple(round(p + (q - p) * t) for p, q in zip(top_rgb, bottom_rgb))
        if not sunk and in_round_rect(x, y, 0.5, KEY_HEIGHT - KEY_RADIUS, KEY_WIDTH, KEY_HEIGHT + KEY_DEPTH, KEY_RADIUS):
            return shadow_rgb
        return bg_rgb

    return raster(KEY_WIDTH, KEY_HEIGHT + KEY_DEPTH, sample)


def dot_image(color: str, bg: str) -> tk.PhotoImage:
    dot_rgb, bg_rgb, r = rgb(color), rgb(bg), DOT_SIZE / 2

    def sample(x: float, y: float) -> tuple[int, int, int]:
        return dot_rgb if (x - r) ** 2 + (y - r) ** 2 <= (r - 0.5) ** 2 else bg_rgb

    return raster(DOT_SIZE, DOT_SIZE, sample)


class Key:
    """A piano key from an old portable cassette player, drawn smooth."""

    def __init__(self, key: str, symbol: str, x: int) -> None:
        self.key = key
        self.symbol = symbol
        self.x = x
        self.is_hover = False
        self.is_down = False
        self.images: dict[tuple, tk.PhotoImage] = {}

    def colors(self) -> tuple[str, str, str, str]:
        return GRAPHITE_HOVER if self.is_hover else GRAPHITE

    def draw(self, canvas: tk.Canvas, bg: str) -> None:
        colors, sunk = self.colors(), self.is_down
        state = (colors, sunk, bg)
        if state not in self.images:
            self.images[state] = key_image(self.symbol, colors, sunk, bg)
        y = (BAR_HEIGHT - KEY_HEIGHT - KEY_DEPTH) // 2
        canvas.create_image(self.x, y, image=self.images[state], anchor="nw")

    def contains(self, x: int) -> bool:
        return self.x <= x <= self.x + KEY_WIDTH


def is_light(color: str) -> bool:
    r, g, b = rgb(color)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b > 140


def fit(text: str, f: tkfont.Font, width: int) -> str:
    if f.measure(text) <= width:
        return text
    while text and f.measure(text + "…") > width:
        text = text[:-1]
    return text + "…"


class Bar:
    def __init__(self, folder: Path, desktop: Desktop | None = None) -> None:
        self.folder = folder
        self.desktop = desktop if desktop is not None else choose_desktop()
        self.status_path = folder / "status.json"
        self.root = tk.Tk()
        self.root.overrideredirect(True)
        self.root.configure(bg=BG)
        self.root.withdraw()
        self.font = tkfont.Font(family=self.desktop.font_family, size=9)
        self.canvas = tk.Canvas(
            self.root, width=BAR_WIDTH, height=BAR_HEIGHT, bg=BG, highlightthickness=0, bd=0
        )
        self.canvas.pack(fill="both", expand=True)
        self.canvas.bind("<Motion>", self.on_motion)
        self.canvas.bind("<Leave>", lambda _e: self.set_hover(None))
        self.canvas.bind("<ButtonPress-1>", self.on_down)
        self.canvas.bind("<ButtonRelease-1>", self.on_up)
        self.geometry = ""
        self.owner = None
        self.status: dict | None = None
        self.bg = BG
        self.muted = MUTED
        self.bg_sampled_at = 0.0
        self.confirm_window: tk.Toplevel | None = None
        self.sent: str | None = None
        self.sent_action = ""
        self.sent_at = 0.0
        self.beat_at = 0.0
        self.confirm_timer: str | None = None
        self.pressed: Key | None = None
        self.log_window: tk.Toplevel | None = None
        self.missing_since: float | None = None
        self.visibility: tuple[bool, str] | None = None
        self.drawn_above: str | None = None
        self.is_closed = False
        self.dots: dict[str, tk.PhotoImage] = {}
        # Each wait the bar has seen, by session and start; None until the first status read.
        self.announced: set[tuple[str, float]] | None = None
        step = KEY_WIDTH + KEY_GAP
        self.pills = {
            "resume": Key("resume", "play", KEYS_LEFT),
            "pause": Key("pause", "pause", KEYS_LEFT + step),
            "stop": Key("stop", "stop", KEYS_LEFT + 2 * step),
        }

    def pill_at(self, x: int) -> Key | None:
        return next((p for p in self.pills.values() if p.contains(x)), None)

    def set_hover(self, pill: Key | None) -> None:
        if all(p.is_hover == (p is pill) for p in self.pills.values()):
            return
        for p in self.pills.values():
            p.is_hover = p is pill
        self.redraw()

    def on_motion(self, event: tk.Event) -> None:
        self.set_hover(self.pill_at(event.x))

    def on_down(self, event: tk.Event) -> None:
        if event.x <= HEAD_RIGHT:
            self.toggle_log()
            return
        pill = self.pill_at(event.x)
        if pill is None:
            return
        self.pressed = pill
        self.press(pill.key)

    def on_up(self, _event: tk.Event) -> None:
        if self.pressed is not None:
            self.pressed = None
            self.redraw()

    def press(self, action: str) -> None:
        if action == "stop":
            self.open_confirm()
        else:
            self.send(action)

    def is_waiting(self) -> bool:
        """The last press is still unread by the controller, and young enough for it to run."""
        unread = self.sent is not None and (self.status or {}).get("lastCommand") != self.sent
        return unread and time.time() - self.sent_at < COMMAND_TTL_SECONDS

    def send(self, action: str) -> None:
        if action != "stop" and self.is_waiting():
            return
        self.sent = write_command(self.folder, action)
        self.sent_action = action
        self.sent_at = time.time()
        self.redraw()

    def popup(self, padx: int, pady: int) -> tuple[tk.Toplevel, tk.Frame, str]:
        """A borderless box in the bar's colours: the window, its inner frame and the text colour."""
        text, border = (LIGHT_TEXT, LIGHT_BORDER) if is_light(self.bg) else (TEXT, BORDER)
        top = tk.Toplevel(self.root)
        top.overrideredirect(True)
        top.configure(bg=border)
        inner = tk.Frame(top, bg=self.bg, padx=padx, pady=pady)
        inner.pack(padx=1, pady=1)
        return top, inner, text

    def show_below(self, top: tk.Toplevel, align_right: bool) -> None:
        """Place a popup 4 px under the bar, at its left or right edge, kept with the Claude window."""
        top.update_idletasks()
        x = self.root.winfo_x() + (self.root.winfo_width() - top.winfo_reqwidth() if align_right else 0)
        top.geometry(f"+{x}+{self.root.winfo_y() + BAR_HEIGHT + 4}")
        top.update_idletasks()
        if self.owner is not None:
            self.desktop.attach(top, self.owner)

    def open_confirm(self) -> None:
        if self.confirm_window is not None:
            return
        top, inner, text = self.popup(14, 10)
        working = int((self.status or {}).get("working", 0))
        question = (f"Stop {working} working session{'s' if working != 1 else ''}?" if self.is_online()
                    else "Stop every working session? The controller is offline.")
        tk.Label(inner, text=question, bg=self.bg, fg=text, font=self.font).pack(anchor="w")
        row = tk.Frame(inner, bg=self.bg)
        row.pack(anchor="e", pady=(10, 0))
        cancel = tk.Label(row, text="Cancel", bg=self.bg, fg=self.muted, font=self.font, padx=10, pady=3, cursor="hand2")
        stop = tk.Label(row, text="Stop", bg=DANGER, fg="#ffffff", font=self.font, padx=12, pady=3, cursor="hand2")
        cancel.pack(side="left")
        stop.pack(side="left", padx=(8, 0))
        cancel.bind("<Button-1>", lambda _e: self.cancel_stop())
        stop.bind("<Button-1>", lambda _e: self.confirm_stop())
        top.bind("<Escape>", lambda _e: self.cancel_stop())
        self.show_below(top, align_right=True)
        top.focus_force()
        self.confirm_window = top
        self.confirm_timer = self.root.after(int(CONFIRM_SECONDS * 1000), self.cancel_stop)
        self.redraw()

    def close_confirm(self) -> None:
        if self.confirm_timer is not None:
            self.root.after_cancel(self.confirm_timer)
            self.confirm_timer = None
        if self.confirm_window is not None:
            self.confirm_window.destroy()
            self.confirm_window = None
        self.redraw()

    def confirm_stop(self) -> None:
        if self.confirm_window is None:
            return
        self.close_confirm()
        self.send("stop")

    def cancel_stop(self) -> None:
        self.close_confirm()

    def apply_background(self, color: str) -> None:
        if color == self.bg:
            return
        self.bg = color
        self.muted = LIGHT_MUTED if is_light(color) else MUTED
        self.root.configure(bg=color)
        self.canvas.configure(bg=color)
        self.dots.clear()
        for pill in self.pills.values():
            pill.images.clear()
        self.redraw()

    def sample_background(self) -> None:
        """Take the title bar's own colour from just left of the bar, so light and dark themes both fit."""
        if not self.geometry or time.time() - self.bg_sampled_at < BG_SAMPLE_SECONDS:
            return
        self.bg_sampled_at = time.time()
        color = self.desktop.background(self.root.winfo_x(), self.root.winfo_y() + BAR_HEIGHT // 2)
        if color is not None:
            self.apply_background(color)

    def is_online(self) -> bool:
        if self.status is None:
            return False
        return time.time() - self.status.get("updatedAt", 0) / 1000 <= OFFLINE_SECONDS

    def waiting(self) -> list[dict]:
        """The sessions waiting on the user, oldest first, as the controller last listed them."""
        listed = (self.status or {}).get("waiting") or []
        found = [w for w in listed if isinstance(w, dict) and isinstance(w.get("since"), (int, float))]
        return sorted(found, key=lambda w: w["since"])

    def announce(self) -> None:
        """One sound for each wait that began since the last read; none for waits open when the bar started."""
        if not self.is_online():
            return
        current = {(str(w.get("sessionId")), w["since"]) for w in self.waiting()}
        fresh = set() if self.announced is None else current - self.announced
        self.announced = current | (self.announced or set())
        if fresh and config_flag(self.folder, "sound", True):
            self.desktop.chime()

    def headline(self) -> tuple[str, str]:
        if not self.is_online():
            return WARN, "controller offline"
        st = self.status or {}
        if st.get("error"):
            return WARN, "error, click for log"
        busy = st.get("busy")
        if busy:
            return ACCENT, f"{busy}…"
        if self.sent is not None and st.get("lastCommand") != self.sent:
            return ACCENT, f"{self.sent_action} sent…"
        working = int(st.get("working", 0))
        subagents = int(st.get("subagents", 0))
        pending = int(st.get("pending", 0))
        waiting = self.waiting()
        if waiting:
            return ASKING, f"{len(waiting)} waiting · {waited(time.time() - waiting[0]['since'] / 1000)} · {working} working"
        text = f"{working} working" + (f" · {subagents} subagent{'s' if subagents != 1 else ''}" if subagents else "")
        text += f" · {pending} paused" if pending else ""
        if not st.get("isScanned", False):
            return WARN, text + " (turns only)"
        return (OK if working > 0 else IDLE), text

    def redraw(self) -> None:
        busy = (self.status or {}).get("busy")
        for pill in self.pills.values():
            confirming = pill.key == "stop" and self.confirm_window is not None
            pill.is_down = busy == pill.key or self.pressed is pill or confirming

        c = self.canvas
        c.delete("all")
        dot, text = self.headline()
        mid = BAR_HEIGHT // 2
        shown = fit(text, self.font, TEXT_WIDTH)
        c.create_text(TEXT_RIGHT, mid, text=shown, fill=self.muted, font=self.font, anchor="e")
        c.create_text(TEXT_RIGHT + 3, mid, text="▾", fill=self.muted, font=self.font, anchor="w")
        if dot not in self.dots:
            self.dots[dot] = dot_image(dot, self.bg)
        c.create_image(DOT_LEFT, mid, image=self.dots[dot], anchor="w")
        for pill in self.pills.values():
            pill.draw(c, self.bg)

    def slot(self, owner) -> tuple[int, int] | None:
        """Where the bar goes in the owner's title bar, None when it would cover the window's buttons."""
        bounds = self.desktop.bounds(owner)
        left = bounds.right - config_number(self.folder, "barRight", self.desktop.right_gap) - BAR_WIDTH
        if left < bounds.left + MIN_LEFT_GAP:
            return None
        return left, bounds.top + config_number(self.folder, "barTop", self.desktop.top_offset)

    def place(self, slot: tuple[int, int]) -> None:
        left, top = slot
        geometry = f"{BAR_WIDTH}x{BAR_HEIGHT}+{left}+{top}"
        if geometry != self.geometry:
            self.geometry = geometry
            self.root.geometry(geometry)

    def toggle_log(self) -> None:
        if self.log_window is not None:
            self.log_window.destroy()
            self.log_window = None
            return
        top, inner, text = self.popup(12, 8)
        waiting = self.waiting()
        if waiting:
            tk.Label(inner, text="Waiting on you", bg=self.bg, fg=ASKING, font=self.font, anchor="w").pack(fill="x")
            for w in waiting:
                title = fit(str(w.get("title") or w.get("sessionId", "")), self.font, TITLE_WIDTH)
                reason = REASONS.get(str(w.get("reason")), str(w.get("reason", "")))
                row = f"{waited(time.time() - w['since'] / 1000):>7}  {title}  ({reason})"
                tk.Label(inner, text=row, bg=self.bg, fg=text, font=self.font, anchor="w", justify="left").pack(fill="x")
            tk.Frame(inner, bg=self.muted, height=1).pack(fill="x", pady=6)
        lines = (self.status or {}).get("log", [])[-12:]
        error = (self.status or {}).get("error")
        if not lines and not error:
            lines = [{"at": time.time() * 1000, "text": "no activity yet"}]
        for line in lines:
            stamp = time.strftime("%H:%M:%S", time.localtime(line["at"] / 1000))
            tk.Label(inner, text=f"{stamp}  {line['text']}", bg=self.bg, fg=text, font=self.font, anchor="w", justify="left", wraplength=520).pack(fill="x")
        if error:
            tk.Label(inner, text=error, bg=self.bg, fg=WARN, font=self.font, anchor="w", justify="left", wraplength=520).pack(fill="x", pady=(6, 0))
        self.show_below(top, align_right=False)
        top.bind("<Button-1>", lambda _e: self.toggle_log())
        self.log_window = top

    def follow(self) -> None:
        """One tick; the next is armed even when this one raises, which Tk then reports."""
        try:
            self.track()
        finally:
            if not self.is_closed:
                self.root.after(TICK_MS, self.follow)

    def track(self) -> None:
        if time.time() - self.beat_at >= HEARTBEAT_SECONDS:
            self.beat_at = time.time()
            write_json(self.folder / "bar.json", {"pid": os.getpid(), "at": int(self.beat_at * 1000)})
        # Read while hidden too: a session that starts waiting while Claude is minimized still sounds.
        self.status = read_status(self.status_path)
        self.announce()
        alive = self.owner is not None and self.desktop.is_alive(self.owner)
        owner = self.owner if alive else self.desktop.find_claude()
        if owner is None:
            if self.missing_since is None:
                self.missing_since = time.time()
                lifecycle(self.folder, "claude window gone")
            if time.time() - self.missing_since >= EXIT_AFTER_SECONDS:
                lifecycle(self.folder, "exit: claude closed")
                self.is_closed = True
                self.root.destroy()
                return
        elif self.missing_since is not None or self.owner is None:
            lifecycle(self.folder, f"claude window found {owner}")
            self.missing_since = None
        if owner is None:
            hidden_because = "no claude window"
        elif self.desktop.is_hidden(owner):
            hidden_because = "claude minimized or not in front"
        else:
            hidden_because = None
        slot = None if hidden_because else self.slot(owner)
        if slot is None:
            self.note_visibility(False, hidden_because or "claude window too narrow for the bar")
            self.owner = owner
            self.root.withdraw()
        else:
            if owner != self.owner or self.root.state() == "withdrawn":
                self.owner = owner
                self.root.deiconify()
                self.root.update_idletasks()
            self.desktop.attach(self.root, owner)
            self.place(slot)
            self.note_visibility(True, f"on claude window {owner}")
            self.note_covered(self.desktop.covered_app(self.root, owner))
            self.sample_background()
            self.redraw()

    def note_visibility(self, shown: bool, reason: str) -> None:
        """One bar.log line each time the bar shows or hides, with why; repeats of a state stay quiet."""
        if (shown, reason) != self.visibility:
            self.visibility = (shown, reason)
            lifecycle(self.folder, f"{'show' if shown else 'hide'}: {reason}")

    def note_covered(self, app: str | None) -> None:
        """One bar.log line when the bar starts being drawn above another app in front, one when it stops."""
        if app != self.drawn_above:
            if app is not None:
                lifecycle(self.folder, f"wrong: bar drawn above {app}, which is in front")
            else:
                lifecycle(self.folder, f"bar back behind the app in front ({self.drawn_above})")
            self.drawn_above = app

    def run(self) -> None:
        self.root.after(0, self.follow)
        self.root.mainloop()


def main() -> int:
    if len(sys.argv) != 2:
        print("usage: titlebar.pyw <bridge folder>", file=sys.stderr)
        return 2
    folder = Path(sys.argv[1])
    folder.mkdir(parents=True, exist_ok=True)
    desktop = choose_desktop()
    desktop.prepare()
    if not desktop.lock(folder):
        lifecycle(folder, "exit: another bar is running")
        return 0
    lifecycle(folder, "start")
    threading.Thread(target=scan_forever, args=(folder,), daemon=True).start()
    Bar(folder, desktop=desktop).run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
