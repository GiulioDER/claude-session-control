"""Test support: every Tk window a test opens is fully transparent.

The bar's tests drive real Tk windows. Drawn opaque, each run flashed about 150 windows on the
person's screen, seen on 2026-12-01 as a flicker while another session ran the tests over and
over. A transparent window is still mapped, stacked and given events like any other, so the
tests check the same behaviour.
"""

from __future__ import annotations

import tkinter as tk

ALPHA = 0.0


def install() -> None:
    """Make every Tk and Toplevel window created from now on transparent; idempotent."""
    for cls in (tk.Tk, tk.Toplevel):
        if getattr(cls.__init__, "unseen", False):
            continue
        original = cls.__init__

        def init(self, *args, _original=original, **kwargs) -> None:
            _original(self, *args, **kwargs)
            self.attributes("-alpha", ALPHA)

        setattr(init, "unseen", True)
        setattr(cls, "__init__", init)
