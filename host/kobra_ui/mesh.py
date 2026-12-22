"""Bed mesh display and encoder actions. Browsing never selects a GTK radio."""

import math
import re
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from functools import lru_cache

from compact_ui import (
    ACC,
    BACK,
    BG,
    BOX,
    DIM,
    FG,
    RED,
    back_arrow,
    buttons,
    get_data,
    rect,
    text,
)
from gi.repository import GLib

from . import common as ui

LOW, HIGH = "#60bbff", "#ffb469"
ACTIONS = ("mesh_probe", "mesh_load", "mesh_clear", "mesh_save")


@dataclass(frozen=True)
class Mesh:
    name: str
    grid: tuple
    bounds: tuple
    points: tuple
    low: float
    high: float


def read_mesh(p, profile=None):
    """Use probed values only, preserving the original coordinates after rotation."""
    status = p._printer.get_stat("bed_mesh") or {}
    try:
        if profile is None:
            raw = status["probed_matrix"]
            x0, y0 = map(float, status["mesh_min"])
            x1, y1 = map(float, status["mesh_max"])
            name = status.get("profile_name") or "Unnamed"
        else:
            saved = status["profiles"][profile]
            params = saved["mesh_params"]
            x0, y0, x1, y1 = (float(params[k]) for k in ("min_x", "min_y", "max_x", "max_y"))
            raw, name = saved["points"], profile
        orientation = p.labels["map"]
        return make_mesh(
            name,
            tuple(tuple(float(z) for z in r) for r in raw),
            (x0, y0, x1, y1),
            orientation.invert_x,
            orientation.invert_y,
            orientation.rotation,
            float(p.mesh_radius or 0),
        )
    except (AttributeError, KeyError, TypeError, ValueError, OverflowError):
        return None


@lru_cache(maxsize=16)
def make_mesh(name, values, bounds, flip_x=False, flip_y=False, rotation=0, radius=0):
    x0, y0, x1, y1 = bounds
    height = len(values)
    width = len(values[0]) if height else 0
    if (
        min(width, height) < 2
        or max(width, height) > 100
        or x0 >= x1
        or y0 >= y1
        or not all(map(math.isfinite, bounds))
        or any(len(r) != width for r in values)
    ):
        return None
    grid = []
    for j, row in enumerate(values):
        line = []
        y = y0 + j * (y1 - y0) / (height - 1)
        for i, z in enumerate(row):
            if not math.isfinite(z):
                return None
            x = x0 + i * (x1 - x0) / (width - 1)
            outside = radius and math.hypot(x - (x0 + x1) / 2, y - (y0 + y1) / 2) > radius + 0.001
            line.append(None if outside else (x, y, z))
        grid.append(tuple(reversed(line)) if flip_x else tuple(line))
    if not flip_y:
        grid.reverse()
    for _ in range((rotation % 360) // 90):
        grid = list(zip(*grid[::-1]))
    points = tuple(
        (j, i, *cell) for j, line in enumerate(grid) for i, cell in enumerate(line) if cell is not None
    )
    if not points:
        return None
    heights = [pt[-1] for pt in points]
    return Mesh(name, tuple(grid), bounds, points, min(heights), max(heights))


def color(z, low, high):
    # A small minimum span prevents a few microns of variation looking extreme.
    fraction = (z - (low + high) / 2) / max((high - low) / 2, 0.025)
    end = LOW if fraction < 0 else HIGH
    return "#" + "".join(
        f"{round(a + abs(fraction) * (int(end[i : i + 2], 16) - a)):02x}"
        for a, i in zip((56, 74, 94), (1, 3, 5))
    )


@lru_cache(maxsize=8)
def tiles(m):
    h, w = len(m.grid), len(m.grid[0])
    dx, dy = 166 / w, 129 / h
    gap = 2 if min(dx, dy) >= 12 else 0
    precision = Decimal("0.01" if w == 4 else "0.001")
    show_values = (w == 4 and dy >= 15) or (w <= 3 and dy >= 21)
    parts = []
    for j, i, _, _, z in m.points:
        x, y = 7 + i * dx, 37 + j * dy
        fill = color(z, m.low, m.high)
        parts.append(
            rect(round(x, 2), round(y, 2), round(dx - gap, 2), round(dy - gap, 2), fill, 4 if gap else 0)
        )
        if show_values:
            value = Decimal(str(z)).quantize(precision, rounding=ROUND_HALF_UP)
            label = str(value if value else abs(value))
            size = min(12, int(dy) - 4) if w == 4 else 13
            while size > 10 and ui.width(label, size, True) >= dx - 3:
                size -= 1
            ink = BG if int(fill[3:5], 16) >= 135 else FG
            if ui.width(label, size, True) < dx - 3:
                parts.append(
                    text(
                        round(x + (dx - gap) / 2, 1),
                        round(y + (dy - gap) / 2 + size * 0.35, 1),
                        label,
                        size,
                        ink,
                        "middle",
                        True,
                    )
                )
    return "".join(parts)


def header(name, back, tag):
    return (
        back_arrow(back)
        + text(34, 24, name, 18, FG, "start", True)
        + text(311, 24, ui.fit(tag, 165, 14), 14, DIM, "end")
    )


def stat(y, label, value, ink):
    return text(185, y, label, 13, DIM) + text(
        185, y + 21, ui.fit(value, 131, 17, True), 17, ink, "start", True
    )


def inspect(m, index, preview=False):
    j, i, x, y, z = m.points[index]
    dx, dy = 166 / len(m.grid[0]), 129 / len(m.grid)
    cx, cy = 7 + (i + 0.5) * dx - 1, 37 + (j + 0.5) * dy - 1
    w, h = max(dx - 4, 9), max(dy - 4, 9)
    body = header("Preview" if preview else "Inspect", True, m.name) + tiles(m)
    for stroke, weight in ((BG, 4), (FG, 2)):
        body += (
            f'<rect x="{cx - w / 2}" y="{cy - h / 2}" width="{w}" height="{h}" '
            f'rx="4" fill="none" stroke="{stroke}" stroke-width="{weight}"/>'
        )
    body += stat(50, "Height Z", f"{z:+.5f}", ACC)
    body += stat(94, "X position", f"{x:.2f}", FG) + stat(138, "Y position", f"{y:.2f}", FG)
    body += ui.middle(188, f"Point {index + 1} / {len(m.points)}   ·   mm", 14, DIM)
    return body + ui.middle(224, "Turn to browse · Press to return", 15, ACC)


def dashboard(p, rows, index):
    m = rows[0].target if rows[0].kind == "mesh_view" else None
    busy = getattr(p, "_kb_mesh_busy", None)
    tag = "Probing…" if busy else "Active · " + m.name if m else "No active mesh"
    body = header("Bed mesh", index == BACK, tag)
    if m:
        body += tiles(m)
        body += stat(50, "High", f"{m.high:+.4f} mm", HIGH)
        body += stat(94, "Low", f"{m.low:+.4f} mm", LOW)
        body += stat(138, "Range", f"{m.high - m.low:.4f} mm", FG)
        x0, y0, x1, y1 = m.bounds
        hint = f"X {x0:.1f}–{x1:.1f}    Y {y0:.1f}–{y1:.1f} mm"
    else:
        problem = getattr(p, "_kb_mesh_error", "")
        if not problem and (p._printer.get_stat("bed_mesh") or {}).get("probed_matrix"):
            problem = "Invalid grid"
        title = "Measuring the bed" if busy else problem or "No mesh loaded"
        body += ui.middle(83, title, 21, RED if problem and not busy else FG)
        body += ui.middle(
            118, "Keep the bed clear" if busy else "Load a profile or calibrate the bed", 15, DIM
        )
        hint = "Waiting for Klipper" if busy else "Preview profiles without loading"
    body += ui.middle(184, "Press to return" if index == BACK else hint, 14, DIM)
    width = 310 / len(rows)
    for i, r in enumerate(rows):
        x = 5 + i * width
        body += rect(x + 2, 193, width - 4, 41, ACC if index == i else BOX, 7)
        body += text(x + width / 2, 219, r.name, 15, BG if index == i else FG, "middle", True)
    return body


def rows(p, side):
    row = ui.Row
    if p.show_create:
        entry = p.labels["profile_name"]
        save = next(
            (w for w in ui.entries(p.content) if getattr(w, "_kb_action", "") == "create_profile"), None
        )
        if not save:
            return [row("Profile name", "entry", entry, entry.get_text() or "Edit")]
        return [
            row("Profile name", "entry", entry, entry.get_text() or "Edit"),
            row("Save new profile", "mesh_save", save, entry.get_text()),
        ]
    if getattr(p, "_kb_mesh_busy", None):
        return [row("Shortcuts", "group", side)] if side else [row("Measuring…")]
    status = p._printer.get_stat("bed_mesh") or {}
    active = read_mesh(p)
    current = status.get("profile_name")
    profiles = []
    available = status.get("profiles") or {}
    for name in sorted(p.profiles, key=lambda s: (s != "default", s.lower())):
        if not name or name not in available or name in p.pending_removals:
            continue
        widgets = p.profiles[name]
        preview = read_mesh(p, name)
        actions = [row("Preview", "mesh_preview", preview)] if preview else []
        if name != current or not active:
            actions.append(row("Load profile", "mesh_load", widgets["name"], name))
        for key, title in (("save", "Overwrite"), ("delete", "Delete")):
            if ui.shown(widgets[key]):
                actions.append(row(title, "button", widgets[key], name))
        if actions:
            profiles.append(row(name, "group", actions, "Active" if name == current and active else ""))
    if active:
        profiles.append(row("Save as…", "click", p.buttons["add"]))
        profiles.append(row("Clear active mesh", "mesh_clear", p.buttons["clear"]))
    if side:
        profiles.append(row("Shortcuts", "group", side))
    result = [row("Inspect", "mesh_view", active)] if active else []
    if profiles:
        result.append(row("Profiles", "group", profiles))
    result.append(row("Calibrate", "mesh_probe", p.buttons["calib"]))
    return result


def signature(p):
    status = p._printer.get_stat("bed_mesh") or {}
    return (
        p.show_create,
        getattr(p, "_kb_mesh_busy", None),
        status.get("profile_name"),
        read_mesh(p),
        tuple(sorted(status.get("profiles") or {})),
        tuple(sorted(p.pending_removals)),
    )


def plan(p, row, d):
    if row.kind != "mesh_probe":
        return ()
    steps = []
    if d.get("toolhead", {}).get("homed_axes") != "xyz":
        steps.append(("Home All", "G28"))
    for cmd, key, label in [
        ("Z_TILT_ADJUST", "z_tilt", "Z tilt"),
        ("QUAD_GANTRY_LEVEL", "quad_gantry_level", "QGL"),
    ]:
        if cmd in p._printer.available_commands and not p._printer.get_stat(key, "applied"):
            steps.append((label, cmd))
    return tuple(steps)


def prompt(row, steps, yes):
    first = " → ".join(name for name, _ in steps)
    title, verb, note = {
        "mesh_probe": ("Calibrate bed?", "Calibrate", "The probe will measure the bed."),
        "mesh_clear": ("Clear active mesh?", "Clear", "Saved profiles will be kept."),
        "mesh_load": ("Load profile?", "Load", row.value),
        "mesh_save": ("Save new profile?", "Save", row.value),
    }[row.kind]
    hint = "First · " + first if first else "Keep the bed clear" if row.kind == "mesh_probe" else ""
    return (
        ui.middle(40, title, 21)
        + ui.middle(78, note, 16, DIM)
        + ui.middle(109, hint, 15, ACC)
        + ui.middle(147, "Press to " + verb.lower() if yes else "Turn right to select " + verb, 14)
        + buttons(("Cancel", verb), int(yes))
    )


def execute(win, p, row, steps):
    try:
        fresh = get_data()
        reason = ui.motion_block(fresh)
    except Exception:
        reason = "Printer status unavailable"
    if reason:
        return win.show_popup_message(reason)
    if (
        win.dialogs
        or win.popup_message
        or win.keyboard
        or not ui.shown(row.target)
        or win._cur_panels[-1] != "bed_mesh"
        or win.panels["bed_mesh"] is not p
        or getattr(p, "_kb_mesh_busy", None)
        or steps != plan(p, row, fresh)
    ):
        return win.show_popup_message("Status changed · Review again")
    status = p._printer.get_stat("bed_mesh")
    if row.kind == "mesh_save":
        name = p.labels["profile_name"].get_text()
        if not re.fullmatch(r"[A-Za-z0-9_.-]{1,32}", name):
            return win.show_popup_message("Use 1–32 letters, digits, dots, dashes or underscores")
        if name in status.get("profiles", {}):
            return win.show_popup_message("Profile already exists · Choose a new name")
        if name != row.value or not p.active_mesh or not read_mesh(p):
            return win.show_popup_message("Mesh changed · Review again")
        row.target.clicked()
    elif row.kind == "mesh_load":
        if row.value in status.get("profiles", {}) and row.value not in p.pending_removals:
            p.send_load_mesh(row.target, row.value)
    elif row.kind == "mesh_clear":
        row.target.clicked()
    elif row.kind == "mesh_probe":
        ticket = p._kb_mesh_busy = object()
        p._kb_mesh_error = ""

        def finish(reply=None, *args):
            if p._kb_mesh_busy is not ticket:
                return False
            p._kb_mesh_busy = None
            if not isinstance(reply, dict) or "error" in reply or "result" not in reply:
                p._kb_mesh_error = "Calibration failed" if reply is not None else "No reply"
                win.show_popup_message(p._kb_mesh_error + " · Check Klipper")
            return False

        GLib.timeout_add_seconds(600, finish)
        script = "\n".join([cmd for _, cmd in steps] + ["BED_MESH_CALIBRATE"])
        try:
            if not win._ws.api.gcode_script(script, finish):
                finish({})
        except Exception:
            finish({})
