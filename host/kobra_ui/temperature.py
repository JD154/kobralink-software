"""Heater selection, target editing and preheat presets."""

import math
import time
from dataclasses import dataclass

from compact_ui import (
    ACC,
    BACK,
    BG,
    BOX,
    DIM,
    FG,
    back_arrow,
    buttons,
    get_data,
    icon,
    rect,
    text,
)
from gi.repository import GLib

from .common import RotaryEditor, Row, fit, list_header, middle, shown


@dataclass
class Preset(Row):
    targets: tuple = ()

    def key(self):
        return self.kind, self.target, self.name, self.targets


# The encoder operates on a draft. Only a separate press can send it.
HEATERS = (("extruder", "Nozzle"), ("heater_bed", "Bed"))


def temperature_rows(p, rows, side):
    primary = []
    extra = []
    for device, name in HEATERS:
        widget = p.devices.get(device, {}).get("temp")
        source = next((r for r in rows if r.target is widget and r.kind == "click"), None)
        if not source:
            return rows
        primary.append(Row(name, "heat_target", widget, device))
        extra.append(Row(name + " keypad", "click", widget, "Advanced"))
    presets = cooldown = None
    steps = []
    others = []
    for r in rows:
        if any(r.target is item.target for item in primary):
            continue
        if r.name == "Preheat presets" and r.kind == "group":
            presets = r
        elif getattr(r.target, "_kb_item", "") == "cooldown":
            cooldown = r
        elif getattr(r.target, "_kb_action", "") == "change_temp_delta":
            steps.append(
                Row("Step " + r.name + " °C", "click", r.target, "✓" if r.name == str(p.tempdelta) else "")
            )
        elif getattr(r.target, "_kb_action", "") == "change_target_temp_incremental":
            steps.append(Row(r.name + " by " + str(p.tempdelta) + " °C", "button", r.target))
        elif getattr(r.target, "_kb_action", "") == "switch_preheat_adjust":
            others.append(Row("Show step controls" if p.show_preheat else "Show presets", "click", r.target))
        else:
            others.append(r)
    if not cooldown:
        return rows
    if presets:
        primary.append(presets)
    elif steps:
        primary.append(Row("Steps", "group", steps))
    if side:
        extra.append(Row("Shortcuts", "group", side))
    return primary + [cooldown, Row("More", "group", others + extra)]


def heat_guard(d, device):
    job = d.get("print_stats", {})
    target = d.get(device, {}).get("target")
    if (
        d.get("webhooks", {}).get("state") != "ready"
        or job.get("state") not in ("standby", "complete", "cancelled", "printing", "paused")
        or not isinstance(target, (float, int))
        or not math.isfinite(target)
        or target < 0
    ):
        return None
    return target, job.get("state"), job.get("filename")


def heat_limits(p, device):
    config = p._printer.get_config_section(device)
    return max(1, math.ceil(float(config.get("min_temp", 0)))), math.floor(float(config["max_temp"]))


def temp_value(target):
    if target is None:
        return "—"
    return f"{target:g}°" if target else "Off"


def draw_heaters(d, index, editing=False):
    back = index == BACK
    body = icon("Temperature", 8, 4, 24, ACC) if editing else back_arrow(back)
    body += text(36, 24, "Temperature", 18, FG, "start", True)
    body += text(309, 24, "Back" if back else "°C", 15, ACC if back else DIM, "end")
    for x, label in ((16, "Heater"), (190, "Current"), (302, "Target")):
        body += text(x, 48, label, 14, DIM, "start" if x == 16 else "end")
    for i, (device, name) in enumerate(HEATERS):
        y = 54 + i * 37
        selected = index == i
        ink = BG if selected else FG
        item = d.get(device, {})
        current = item.get("temperature")
        now = f"{current:.1f}°" if isinstance(current, (int, float)) else "—"
        target = temp_value(item.get("target"))
        body += rect(6, y, 308, 34, ACC if selected else BOX, 6)
        body += icon(name.lower(), 13, y + 6, 22, ink) + text(41, y + 23, name, 17, ink, "start", True)
        body += text(190, y + 23, now, 17, ink, "end") + text(302, y + 24, target, 20, ink, "end", True)
    return body


def draw_temperature(p, d, rows, index):
    body = draw_heaters(d, index)
    note, until = getattr(p, "_kb_heat_note", ("", 0))
    if index == BACK:
        hint = "Press to return"
    elif index < 2:
        r = rows[index]
        hint = note if time.monotonic() < until else "Press to adjust " + r.name.lower()
    elif rows[index].name == "More":
        hint = "Heater selection · Tools · Sensors"
    else:
        names = ", ".join(dict(HEATERS).get(h, h) for h in p.active_heaters)
        hint = ("Applies to " + names) if names else "Choose heaters in More"
    body += middle(151, hint, 14, DIM)
    labels = ["Presets" if r.name == "Preheat presets" else r.name for r in rows[2:]]
    return body + buttons(labels, index - 2)


class HeatEditor(RotaryEditor):
    def __init__(self, row, d, limits):
        super().__init__(row, heat_guard(d, row.value), limits)

    def draw(self, d):
        body = draw_heaters(d, int(self.device == "heater_bed"), editing=True)
        changed = self.draft != self.guard[0]
        value = f"{self.draft:g} °C" if self.draft else "Off"
        body += text(12, 156, "New target", 16, DIM)
        body += text(308, 159, value, 27, ACC, "end", True)
        span = 294 * self.draft / max(1, self.maximum)
        body += rect(13, 171, 294, 7, BOX, 3)
        if span:
            body += rect(13, 171, min(294, span), 7, ACC, 3)
        body += text(12, 196, "Off", 13, DIM) + text(308, 196, f"{self.maximum} °C", 13, DIM, "end")
        if changed:
            hint = "Press to apply" if self.draft else "Press to turn off"
        else:
            hint = "Turn to adjust"
        return body + middle(226, hint + " · Hold to cancel", 15, ACC)

    def apply(self, win, p, row, source):
        def note(msg):
            p._kb_heat_note = (msg, time.monotonic() + 3)

        try:
            fresh = get_data()
            limits = heat_limits(p, self.device)
        except Exception:
            return note("Status unavailable · Try again")
        pending = vars(p).setdefault("_kb_heat_pending", {})
        if (
            not self.valid()
            or self.draft == self.guard[0]
            or self.guard != heat_guard(fresh, self.device)
            or limits != (self.minimum, self.maximum)
            or time.monotonic() >= self.expires
            or win.dialogs
            or win.popup_message
            or win.keyboard
            or not shown(row.target)
            or win._cur_panels[-1] != "temperature"
            or win.panels["temperature"] is not p
            or p.devices[self.device]["temp"] is not row.target
            or self.device in pending
        ):
            return note("Status changed · Review target")
        value = self.draft
        ticket = pending[self.device] = object()
        source.fast_until = time.monotonic() + 4
        note("Setting " + self.name.lower() + "…")

        def finish(msg):
            if pending.get(self.device) is ticket:
                del pending[self.device]
                note(msg)
            return False

        def check():
            if pending.get(self.device) is not ticket:
                return False
            if source.read().get(self.device, {}).get("target") == value:
                return finish(self.name + " · " + temp_value(value))
            return True

        def ack(reply, *args):
            if pending.get(self.device) is not ticket:
                return False
            if not isinstance(reply, dict) or "error" in reply or "result" not in reply:
                return finish("Request failed · Check Klipper")
            GLib.timeout_add(150, check)
            return False

        GLib.timeout_add_seconds(5, finish, "Check " + self.name.lower() + " target")
        try:
            api = win._ws.api
            if self.device == "heater_bed":
                ok = api.set_bed_temp(value, ack)
            else:
                ok = api.set_tool_temp(p._printer.get_heater_tool_number(self.device), value, ack)
            if not ok:
                finish("Klipper unavailable")
        except Exception:
            finish("Request failed · Check Klipper")


def preset_rows(p):
    result = []
    for name, settings in p.preheat_options.items():
        button = p.labels.get(name)
        if name == "cooldown" or not shown(button):
            continue
        values = []
        for heater in ("extruder", "heater_bed"):
            target = settings.get(heater, settings.get("bed") if heater == "heater_bed" else None)
            if heater not in p.active_heaters or target is None:
                values.append("—")
            else:
                values.append(f"{float(target):g} °C" if float(target) else "Off")
        result.append(Preset(str(name), "button", button, "", tuple(values)))
    return result


def draw_presets(title, rows, index):
    start = max(0, min(index - 1, len(rows) - 4))
    body = list_header(title, index, len(rows))
    body += (
        text(15, 55, "Material", 14, ACC)
        + text(187, 55, "Nozzle", 14, ACC, "middle")
        + text(269, 55, "Bed", 14, ACC, "middle")
    )
    for j, r in enumerate(rows[start : start + 4], start):
        y = 65 + (j - start) * 34
        sel = j == index
        ink = BG if sel else FG
        body += rect(6, y, 308, 32, ACC if sel else BOX if j % 2 else BG, 5)
        body += text(15, y + 22, fit(r.name, 129, 17, sel), 17, ink, "start", sel)
        for x, value in zip((187, 269), r.targets):
            body += text(x, y + 22, fit(value, 81, 16), 16, ink, "middle")
    hint = (
        "Press to return"
        if index == BACK
        else "—  Unchanged"
        if any("—" in r.targets for r in rows)
        else "Press to review"
    )
    return body + text(160, 226, hint, 14, DIM, "middle")


def confirm_preset(row, yes):
    body = middle(30, "Apply preset?", 17, ACC) + middle(65, row.name, 21)
    for y, name, value in zip((84, 121), ("Nozzle", "Bed"), row.targets):
        body += rect(8, y, 304, 33, BOX, 5) + text(18, y + 23, name, 16, FG)
        body += text(
            300, y + 23, "Unchanged" if value == "—" else value, 16, DIM if value == "—" else ACC, "end", True
        )
    return body + buttons(("Cancel", "Apply preset"), int(yes))
