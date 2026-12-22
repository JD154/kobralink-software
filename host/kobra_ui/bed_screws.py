"""Screw tilt results, turn diagrams and guarded leveling commands."""

import math
from dataclasses import dataclass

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
    icon,
    rect,
    text,
)
from gi.repository import GLib

from .common import Row, fit, middle, motion_block, shown

# Bed coordinates already include the probe offset and KS display rotation.
BED_POSITIONS = {
    "bl": "Rear left",
    "bm": "Rear middle",
    "br": "Rear right",
    "lm": "Left middle",
    "center": "Center",
    "rm": "Right middle",
    "fl": "Front left",
    "fm": "Front middle",
    "fr": "Front right",
}
BED_CORNERS = ("bl", "br", "fl", "fr")
BED_ACTIONS = ("bed_probe", "bed_move", "bed_disable")
AMBER = "#ffcc80"


@dataclass(frozen=True)
class Screw:
    name: str
    base: bool
    sign: str
    minutes: int
    z: float

    @property
    def direction(self):
        if self.base:
            return "Reference"
        if not self.minutes:
            return "No adjustment"
        return "Clockwise" if self.sign == "CW" else "Counterclockwise"

    @property
    def amount(self):
        turns, part = divmod(self.minutes, 60)
        if not turns:
            return f"{part} min"
        if not part:
            return f"{turns} full turn" + ("s" if turns != 1 else "")
        return f"{turns}x + {part} min"

    @property
    def short(self):
        if self.base:
            return "Reference"
        if not self.minutes:
            return "No turn"
        if self.minutes >= 60:
            return f"{self.sign} {self.minutes * 6}°"
        return f"{self.sign} {self.amount}"


def screw_readings(p):
    """Match Klipper IDs to displayed positions, never to dict or GTK order."""
    data = p._printer.get_stat("screws_tilt_adjust") or {}
    results = data.get("results") or {}
    if not results:
        return {}, "No reading"
    config = p._printer.get_config_section("screws_tilt_adjust")
    found = {}
    try:
        for key, item in results.items():
            x, y = map(float, config[key].split(","))
            pos = next(
                k
                for k, xy in p.screw_positions.items()
                if math.isclose(x + p.x_offset, xy[0]) and math.isclose(y + p.y_offset, xy[1])
            )
            turns, part = map(int, item["adjust"].split(":"))
            z = float(item["z"])
            if (
                pos in found
                or turns < 0
                or not 0 <= part <= 60
                or not math.isfinite(z)
                or item["sign"] not in ("CW", "CCW")
                or type(item["is_base"]) is not bool
            ):
                raise ValueError
            found[pos] = Screw(BED_POSITIONS[pos], item["is_base"], item["sign"], 60 * turns + part, z)
        if found.keys() != p.screw_positions.keys() or sum(s.base for s in found.values()) != 1:
            raise ValueError
    except (KeyError, ValueError, TypeError, AttributeError, StopIteration, OverflowError):
        return {}, "Check readings"
    return found, "Limit exceeded" if data.get("error") else "Last reading"


def bed_rows(p, side):
    positions = [k for k in BED_POSITIONS if k in p.screw_positions]
    tools = [Row(BED_POSITIONS[k], "bed_move", p.buttons[k], "Move nozzle") for k in positions]
    tools.append(Row("Disable motors", "bed_disable", p.buttons["dm"]))
    if side:
        tools.append(Row("Shortcuts", "group", side))
    if "screws" not in p.buttons:
        return tools
    busy = getattr(p, "_kb_probing", None)
    error = getattr(p, "_kb_probe_error", "")
    readings, state = ({}, "Measuring…") if busy else ({}, error) if error else screw_readings(p)
    label = "Measuring…" if busy else "Measure again" if readings else "Measure screws"
    rows = [Row(label, "bed_probe", p.buttons["screws"], state)]
    for k in positions:
        s = readings.get(k)
        if s:
            rows.append(Row(s.name, "screw", s, s.short))
    rows.append(Row("Tools", "group", tools))
    return rows


def draw_bed(rows, index):
    # Focus order starts with the repeat action. The four tiles are read-only.
    state = rows[0].value
    warn = state not in ("No reading", "Last reading", "Measuring…")
    body = back_arrow(index == BACK) + text(34, 24, "Bed level", 18, FG, "start", True)
    body += text(309, 24, state, 14, RED if warn else DIM, "end")
    readings = [r.target for r in rows[1:-1]]
    hint = "60 min = 1 full turn"
    if not readings:
        busy = state == "Measuring…"
        body += icon("waiting" if busy else "fault" if warn else "bed", 142, 47, 36, RED if warn else ACC)
        body += middle(110, "Keep the bed clear" if busy else "Adjust bed screws", 19)
        body += middle(137, "Waiting for Klipper" if busy else "Measure each screw with the probe", 14, DIM)
        hint = "Results will appear here" if busy else "Press to review" if index == 0 else ""
    else:
        for i, s in enumerate(readings):
            x, y = 7 + 155 * (i % 2), 36 + 63 * (i // 2)
            focused = index == i + 1
            ink = BG if focused else FG
            col = ink if focused else DIM if s.base else AMBER if s.minutes >= 6 else ACC
            body += rect(x, y, 150, 58, ACC if focused else BOX, 7)
            body += text(x + 11, y + 21, s.name, 15, ink)
            value = s.short
            body += text(x + 11, y + 46, fit(value, 133, 17, True), 17, col, "start", True)
            if focused:
                hint = s.direction + " · Press for dial"
        if index == 0:
            biggest = max((s for s in readings if not s.base), key=lambda s: s.minutes)
            hint = (
                "Check " + biggest.name.lower() + " first"
                if biggest.minutes >= 6
                else "All adjustments under 6 min"
                if not warn
                else "Check the deviation limit"
            )
    if index == BACK:
        hint = "Press to return"
    if index == len(rows) - 1:
        hint = "Move nozzle · Disable motors"
    body += middle(181, hint, 14, DIM)
    for j, x, w in ((0, 7, 195), (len(rows) - 1, 207, 105)):
        body += rect(x, 193, w, 41, ACC if index == j else BOX, 7)
        body += text(x + w / 2, 219, rows[j].name, 16, BG if index == j else FG, "middle", True)
    return body


def turn_dial(s):
    """Clock face, starting at twelve. The arc shows the fractional turn."""
    part = s.minutes % 60
    sign = 1 if s.sign == "CW" else -1

    def point(minute, r):
        a = math.pi * minute / 30
        return 68 + math.sin(a) * r, 111 - math.cos(a) * r

    body = '<circle cx="68" cy="111" r="51" fill="' + BOX + '"/>'
    for i in range(0, 60, 5):
        x, y = point(i, 37 if i % 15 == 0 else 41)
        u, v = point(i, 46)
        body += f'<path d="M{x} {y}L{u} {v}" stroke="{DIM}" stroke-width="2"/>'
    if s.base or not s.minutes:
        return body + icon("ready", 51, 94, 34, ACC)
    x, y = point(sign * part, 52)
    if part:
        body += f'<path d="M68 59 A52 52 0 {int(part > 30)} {int(sign > 0)} {x} {y}" fill="none" stroke="{ACC}" stroke-width="5"/>'
    else:
        body += f'<circle cx="68" cy="111" r="52" fill="none" stroke="{ACC}" stroke-width="4"/>'
    body += f'<path d="M68 111L{x} {y}" stroke="{ACC}" stroke-width="3"/>'
    angle = sign * part * 6 + (180 if sign < 0 else 0)
    body += f'<path d="M8 0 L-4 -7 L-4 7 Z" transform="translate({x} {y}) rotate({angle})" fill="{ACC}"/>'
    return body + f'<circle cx="68" cy="111" r="5" fill="{ACC}"/>'


def draw_screw(s):
    body = (
        back_arrow(True)
        + text(35, 25, s.name, 18, FG, "start", True)
        + text(309, 24, "Last reading", 14, DIM, "end")
    )
    body += turn_dial(s) + text(133, 76, s.direction, 16, ACC, "start", True)
    if s.base or not s.minutes:
        body += text(133, 114, "Leave as is", 20, FG, "start", True)
    else:
        body += text(133, 110, fit(s.amount, 172, 21, True), 21, FG, "start", True)
        body += text(133, 138, f"{s.minutes * 6}° total", 16, DIM)
    body += middle(187, f"Z {s.z:+.3f} mm   ·   60 min = 1 turn", 14, DIM)
    return body + middle(224, "Turn to browse · Press to return", 15, ACC)


def bed_plan(p, row, d):
    if row.kind == "bed_disable":
        return ()
    steps = []
    if d.get("toolhead", {}).get("homed_axes") != "xyz":
        steps.append("Home All")
    if p._printer.config_section_exists("z_tilt"):
        steps.append("Z tilt")
    return tuple(steps)


def bed_prompt(row, steps, yes):
    if row.kind == "bed_disable":
        title, verb, note = "Disable motors?", "Disable", "Axes will no longer hold position."
    elif row.kind == "bed_move":
        title, verb, note = (
            "Move to " + row.name.lower() + "?",
            "Move",
            "The nozzle will lower at this screw.",
        )
    else:
        title, verb, note = "Measure bed screws?", "Measure", "The probe will visit each screw."
    hint = "Home again before moving" if row.kind == "bed_disable" else "Keep the bed clear"
    body = middle(37, title, 20) + middle(76, note, 15, DIM)
    body += middle(106, "First · " + " → ".join(steps) if steps else hint, 15, ACC)
    body += middle(147, "Press to " + verb.lower() if yes else "Turn right to select " + verb, 14)
    return body + buttons(("Cancel", verb), int(yes))


def run_bed_action(win, p, row, plan):
    try:
        fresh = get_data()
        reason = motion_block(fresh)
    except Exception:
        reason = "Printer status unavailable"
    if reason:
        return win.show_popup_message(reason)
    if row.kind != "bed_disable" and not isinstance(fresh.get("toolhead", {}).get("homed_axes"), str):
        return win.show_popup_message("Homing status unavailable")
    if (
        not shown(row.target)
        or win.dialogs
        or win.popup_message
        or win.keyboard
        or win._cur_panels[-1] != "bed_level"
        or win.panels["bed_level"] is not p
        or getattr(p, "_kb_probing", None)
        or plan != bed_plan(p, row, fresh)
    ):
        return win.show_popup_message("Status changed · Review again")
    if row.kind != "bed_probe":
        if (
            row.kind == "bed_move"
            and p._printer.get_stat("toolhead", "homed_axes") != fresh["toolhead"]["homed_axes"]
        ):
            return win.show_popup_message("Homing changed · Review again")
        row.target.clicked()
        return
    # Submit KS's homing / tilt / probe sequence as one request. Stop on
    # the first error and never present a failed run as a new measurement.
    script = [{"Home All": "G28", "Z tilt": "Z_TILT_ADJUST"}[step] for step in plan]
    ticket = p._kb_probing = object()
    p._kb_probe_error = ""

    def done(reply=None, *_):
        if p._kb_probing is not ticket:
            return False
        p._kb_probing = None
        if not isinstance(reply, dict) or "error" in reply or "result" not in reply:
            p._kb_probe_error = "Probe failed" if reply is not None else "No reply"
        return False

    GLib.timeout_add_seconds(300, done)
    try:
        if not win._ws.api.gcode_script("\n".join(script + ["SCREWS_TILT_CALCULATE"]), done):
            done({})
    except Exception:
        done({})
