"""Shared list rendering, widget traversal, rotary drafts and motion checks."""

import math
import textwrap
import time
from dataclasses import dataclass
from functools import lru_cache

import cairo
from compact_ui import (
    ACC,
    BACK,
    BG,
    BOX,
    DIM,
    FG,
    RED,
    back_arrow,
    badge,
    icon,
    rect,
    text,
)
from gi.repository import Gtk
from printer_profile import AFC


def draw_list(title, rows, index, subtitle="", allow_back=True):
    error_header = rows[-1].kind == "connection"
    if error_header:
        rows = rows[:-1]
    n = len(rows)
    count = 5 if subtitle else 6
    start = 0 if index == n else max(0, min(index - 2, n - count))
    body = (
        back_arrow(index == BACK)
        + text(34, 25, "Print error", 18, RED, "start", True)
        + badge({}, index == n, True)
        if error_header
        else list_header(title, index, n, allow_back)
    )
    if subtitle:
        body += text(12, 57, fit(subtitle, 302, 15), 15, ACC)
    for j, row in enumerate(rows[start : start + count], start):
        y = 42 + (6 - count + j - start) * 33
        sel = j == index
        col = BG if sel else FG
        val = fit(row.value, 126, 14, False) if row.value else ""
        arrow = row.kind != "info" and not val
        wide = 277 if arrow else 292 - width(val, 14, False) - (12 if val else 0)
        name = "★ " + row.name if getattr(row, "favorite", False) else row.name
        size = 16 if width(name, 17, sel) > wide else 17
        body += rect(6, y, 308, 31, ACC if sel else BOX if j % 2 else BG, 5)
        body += text(15, y + 22, fit(name, wide, size, sel), size, col, "start", sel)
        if val:
            body += text(304, y + 21, val, 14, BG if sel else DIM, "end")
        if arrow:
            body += icon("right", 288, y + 6, 19, col)
    return body


@lru_cache(maxsize=1600)
def width(s, size, bold):
    cr = cairo.Context(cairo.ImageSurface(cairo.FORMAT_ARGB32, 1, 1))
    cr.select_font_face("DejaVu Sans", 0, 1 if bold else 0)
    cr.set_font_size(size)
    return cr.text_extents(s).x_advance


def fit(s, px=268, size=16, bold=False):
    s = " ".join(str(s).split())[:240]
    if width(s, size, bold) <= px - 5:
        return s
    while s and width(s + "…", size, bold) > px - 5:
        s = s[:-1]
    return s + "…"


def middle(y, label, sz=16, col=FG):
    return text(160, y, fit(label, 304, sz, True), sz, col, "middle", True)


def label(w):
    if isinstance(w, Gtk.Label):
        return w.get_text().strip()
    if isinstance(w, Gtk.Button) and w.get_label() and "<" not in w.get_label():
        return w.get_label().strip()
    if isinstance(w, Gtk.Container):
        return " ".join(x.get_text().strip() for x in walk(w) if isinstance(x, Gtk.Label) and x.get_visible())
    return ""


def walk(w):
    if isinstance(w, Gtk.Container):
        for x in w.get_children():
            yield x
            yield from walk(x)


def siblings(w):
    child = w
    for _ in range(4):
        par = child.get_parent()
        if not isinstance(par, Gtk.Container):
            break
        for other in par.get_children():
            if other == child or isinstance(other, (Gtk.Button, Gtk.Entry, Gtk.ComboBox)):
                continue
            if isinstance(other, Gtk.Label) and label(other):
                return label(other)
            if isinstance(other, Gtk.Box):
                for x in other.get_children():
                    if isinstance(x, Gtk.Label) and label(x):
                        return label(x)
        child = par
    return ""


def shown(w):
    return w is not None and w.get_mapped() and w.is_sensitive()


def entries(root):
    def visit(w):
        if not w.get_mapped():
            return
        if isinstance(
            w,
            (
                Gtk.Button,
                Gtk.Switch,
                Gtk.Entry,
                Gtk.ComboBox,
                Gtk.Scale,
                Gtk.DrawingArea,
                Gtk.TextView,
                Gtk.TreeView,
            ),
        ):
            if w.is_sensitive() or isinstance(w, (Gtk.DrawingArea, Gtk.TextView)):
                yield w
        elif isinstance(w, Gtk.Image) and w.get_allocated_height() >= 54:
            yield w
        elif isinstance(w, Gtk.Container):
            for child in w.get_children():
                yield from visit(child)

    def pos(w):
        coord = w.translate_coordinates(root, 0, 0)
        return tuple(reversed(coord)) if coord else (0, 0)

    return sorted(visit(root), key=pos)


@dataclass
class Row:
    name: str
    kind: str = "info"
    target: object = None
    value: str = ""

    def key(self):
        return self.kind, self.target if not isinstance(self.target, list) else self.name


class RotaryEditor:
    def __init__(self, row, guard, limits):
        self.name, self.device = row.name, row.value
        self.guard = guard
        self.minimum, self.maximum = limits
        self.draft = self.guard[0]
        self.direction = self.streak = 0
        self.last_turn = 0
        self.expires = time.monotonic() + 60

    def valid(self):
        return self.draft == 0 or self.minimum <= self.draft <= self.maximum

    def input(self, delta, tap):
        now = time.monotonic()
        if now >= self.expires:
            return "cancel"
        if delta:
            self.expires = now + 60
            direction = 1 if delta > 0 else -1
            # Count consecutive packets, not raw detents. A single delayed
            # packet or a reversal must never trigger a large accelerated step.
            if direction != self.direction or now - self.last_turn >= 0.16:
                self.streak = 0
            self.streak += 1
            self.direction, self.last_turn = direction, now
            step = 10 if self.streak >= 7 and self.device == "extruder" else 5 if self.streak >= 4 else 1
            base = math.floor(self.draft) if delta > 0 else math.ceil(self.draft)
            value = base + delta * step
            if 0 < value < self.minimum:
                value = self.minimum if delta > 0 else 0
            self.draft = max(0, min(self.maximum, value))
            return
        if tap:
            if self.draft == self.guard[0] or not self.valid():
                return "cancel"
            return "apply"


def list_header(title, index, n, allow_back=True):
    focused = allow_back and index == BACK
    return (
        (back_arrow(focused) if allow_back else "")
        + text(34 if allow_back else 12, 25, fit(title, 205, 18, True), 18, FG, "start", True)
        + text(
            309, 24, "Back" if focused else f"{index + 1} / {n}", 14, ACC if focused else DIM, "end", focused
        )
    )


def pretty(s):
    return str(s or "").replace("_", " ").replace("-", " ").strip().capitalize()


def motion_block(d):
    if d.get("webhooks", {}).get("state") != "ready":
        return "Waiting for Klipper"
    if (
        d.get("print_stats", {}).get("state") not in ("standby", "complete", "cancelled")
        or d.get("pause_resume", {}).get("is_paused") is not False
    ):
        return "Printer not idle"
    if d.get("manual_probe", {}).get("is_active") is not False:
        return "Finish probing first"
    if d.get("idle_timeout", {}).get("state") not in ("Idle", "Ready"):
        return "Printer busy"
    afc = d.get("AFC", {})
    if (AFC or afc) and (afc.get("current_state") not in ("Idle", "Initialized") or afc.get("error_state")):
        return "Check AFC first"
    return ""


def readout(title, msg):
    lines = textwrap.wrap(" ".join(str(msg).split()), 30, break_long_words=True) or ["—"]
    return [Row(x, "info") for x in lines]
