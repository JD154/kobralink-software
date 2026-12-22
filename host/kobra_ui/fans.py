"""Manual fan controls and read-only automatic fan status."""

import math
import re
import time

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

from .common import RotaryEditor, Row, fit, middle, pretty, shown


def fan_name(device):
    if device == "fan":
        return "Part Fan"
    return device.partition(" ")[2].replace("_", " ").strip().title() or pretty(device)


def adjustable_fan(p, device):
    return (device == "fan" or re.fullmatch(r"fan_generic [a-zA-Z0-9_.-]+", device)) and (
        p.devices.get(device, {}).get("changeable") is True
    )


def fan_percent(p, device):
    raw = (p._printer.get_stat(device) or {}).get("speed")
    if not isinstance(raw, (int, float)) or not math.isfinite(raw) or not 0 <= raw <= 1:
        return None
    # KlipperScreen compensates for max_power and off_below.
    return max(0, min(100, round(100 * p._printer.get_fan_speed(device))))


def fan_guard(p, d, device):
    job = d.get("print_stats", {})
    if (
        not adjustable_fan(p, device)
        or d.get("webhooks", {}).get("state") != "ready"
        or job.get("state") not in ("standby", "complete", "cancelled", "printing", "paused")
    ):
        return None
    speed = fan_percent(p, device)
    if speed is None:
        return None
    return speed, job["state"], job.get("filename"), p._printer.get_stat(device)["speed"]


def fan_rows(p):
    rows = []
    automatic = []
    for device in sorted(p.devices):
        if adjustable_fan(p, device):
            rows.append(Row(fan_name(device), "fan_speed", p.devices[device]["scale"], device))
        else:
            speed = fan_percent(p, device)
            automatic.append(Row(fan_name(device), value="—" if speed is None else f"{speed}%"))
    if not rows:
        return automatic
    if len(rows) == 1:
        r = rows[0]
        rows.extend([Row("Off", "fan_off", r.target, r.value), Row("Max", "fan_max", r.target, r.value)])
    if automatic and len(automatic) + sum(r.kind == "fan_speed" for r in rows) > 3:
        rows.append(Row("Auto", "group", automatic))
    return rows


def draw_fans(p, rows, index):
    manual = [r for r in rows if r.kind == "fan_speed"]
    n = len(manual)
    back = index == BACK
    body = back_arrow(back) + text(36, 24, "Fans", 18, FG, "start", True)
    body += text(309, 24, "Back" if back else "Speed", 15, ACC if back else DIM, "end")
    devices = [r.value for r in manual]
    auto = [k for k in sorted(p.devices) if k not in devices]
    if n + len(auto) <= 3:
        devices += auto
    start = max(0, min(index - 1, n - 3))
    for i, device in enumerate(devices[start : start + 3], start):
        y = 35 + (i - start) * 34
        selected = index == i and i < n
        ink = BG if selected else FG if i < n else DIM
        speed = fan_percent(p, device)
        label = "—" if speed is None else f"{speed}%"
        body += rect(6, y, 308, 31, ACC if selected else BOX if i < n else BG, 6)
        body += text(
            15, y + 22, fit(fan_name(device), 215 if i < n else 170, 16, True), 16, ink, "start", True
        )
        if i >= n:
            body += text(235, y + 21, "Auto", 14, DIM, "end")
        body += text(302, y + 23, label, 18, ink, "end", True)
    note, until = getattr(p, "_kb_fan_note", ("", 0))
    if back:
        hint = "Press to return"
    elif time.monotonic() < until:
        hint = note
    elif index < n:
        hint = "Press to adjust speed"
    elif rows[index].kind in ("fan_off", "fan_max"):
        hint = "Review 0%" if rows[index].kind == "fan_off" else "Review 100%"
    elif rows[index].name == "Auto":
        hint = "Automatic fans · View only"
    else:
        hint = "Press for shortcuts"
    body += middle(155, hint, 14, DIM)
    return body + (buttons([r.name for r in rows[n:]], index - n) if len(rows) > n else "")


class FanEditor(RotaryEditor):
    def __init__(self, row, guard):
        super().__init__(row, guard, (1, 100))
        self.kind = row.kind
        self.name = fan_name(self.device)
        if row.kind == "fan_off":
            self.draft = 0
        if row.kind == "fan_max":
            self.draft = 100

    def draw(self, d):
        body = text(12, 25, fit(self.name, 300, 19, True), 19, FG, "start", True)
        body += rect(6, 40, 308, 86, BOX, 7)
        body += text(18, 65, "Current", 16, DIM) + text(301, 65, "New speed", 16, DIM, "end")
        body += text(18, 107, f"{self.guard[0]}%", 29, FG, "start", True)
        body += icon("right", 145, 79, 27, DIM)
        body += text(301, 109, f"{self.draft}%", 35, ACC, "end", True)
        body += rect(13, 147, 294, 8, BOX, 4)
        if self.draft:
            body += rect(13, 147, 2.94 * self.draft, 8, ACC, 4)
        body += text(12, 178, "Off", 14, DIM) + text(308, 178, "100%", 14, DIM, "end")
        hint = (
            "Turn to adjust"
            if self.draft == self.guard[0]
            else "Press to apply"
            if self.draft
            else "Press to turn off"
        )
        return body + middle(220, hint + " · Hold to cancel", 15, ACC)

    def apply(self, win, p, row, source):
        def note(msg):
            p._kb_fan_note = (msg, time.monotonic() + 3)

        device = self.device
        try:
            fresh = get_data(device)
        except Exception:
            return note("Status unavailable · Try again")
        pending = vars(p).setdefault("_kb_fan_pending", {})
        if (
            self.guard != fan_guard(p, fresh, device)
            or fresh.get(device, {}).get("speed") != self.guard[-1]
            or not self.valid()
            or self.draft == self.guard[0]
            or time.monotonic() >= self.expires
            or row.value != device
            or row.kind != self.kind
            or device in pending
            or win.dialogs
            or win.popup_message
            or win.keyboard
            or not shown(row.target)
            or win._cur_panels[-1] != "fan"
            or win.panels["fan"] is not p
            or p.devices[device]["scale"] is not row.target
            or row.target.has_grab()
        ):
            return note("Status changed · Review speed")
        deadline = pending[device] = time.monotonic() + 4

        def check():
            if pending.get(device) != deadline:
                return False
            actual = fan_percent(p, device)
            if actual != self.draft and time.monotonic() < deadline:
                return True
            del pending[device]
            note(f"{self.name} · {actual}%" if actual == self.draft else "Check reported fan speed")
            return False

        try:
            # Only this explicit press invokes the native release handler.
            p.update_fan_speed(row.target, device, self.draft / 100)
            note(f"Setting {self.draft}%…")
            GLib.timeout_add(200, check)
        except Exception:
            pending.pop(device, None)
            note("Request failed · Check Klipper")
