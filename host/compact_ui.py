"""Home, printer status, AFC and top-level encoder navigation."""

import html
import http.client
from urllib.parse import quote
import json
import re
import struct
import sys
import threading
import time
from gi.repository import Gtk, GdkPixbuf, GLib, GObject

from printer_profile import AFC, LANES, QUERY, HOME, MORE, ADJUST

PANELS = {
    "Print": "gcodes",
    "Temperature": "temperature",
    "Move": "move",
    "Extrude": "extrude",
    "Macros": "gcode_macros",
}
PANELS.update(
    {
        "Settings": "settings",
        "Fan": "fan",
        "Bed level": "bed_level",
        "Bed mesh": "bed_mesh",
        "System": "system",
    }
)
BG, FG, DIM, BOX, ACC, RED = "#0c121c", "#f5f8ff", "#b1bece", "#1b2838", "#55ebca", "#ff958e"
PATH = {
    "Extrude": "M7 3h10v8l-3 4h-4l-3-4zM7 8h10M12 15v4M6 21h12",
    "Print": "M5 9V3h14v6M5 18H2V9h20v9h-3M6 14h12v8H6zM18 11.5h1M9 18h6",
    "Temperature": "M9 14V5a3 3 0 0 1 6 0v9a5 5 0 1 1-6 0ZM12 9v9m-1 0a1 1 0 1 0 2 0 1 1 0 1 0-2 0M18 5h3m-3 4h2",
    "Move": "M2 12h20M12 2v20M9 5l3-3 3 3m-6 14 3 3 3-3M5 9l-3 3 3 3m14-6 3 3-3 3",
    "AFC": "M20 11a9 9 0 1 1-18 0 9 9 0 1 1 18 0ZM14 11a3 3 0 1 1-6 0 3 3 0 1 1 6 0ZM11 20h11M11 5v.5M11 16.5v.5M5 11h.5M16.5 11h.5",
    "Macros": "M13 2 4 14h7l-1 8 10-13h-8z",
    "More": "M3 3h7v7H3zM14 3h7v7h-7zM3 14h7v7H3zM14 14h7v7h-7z",
    "bed": "M2 19h20M4 22h16M6 15c3-5-4-5 0-11M12 15c3-5-4-5 0-11M18 15c3-5-4-5 0-11",
    "nozzle": "M4 3h16v5H4zM6 8v5l4 4h4l4-4V8M12 20v2",
    "ready": "M6.8 12.2l3.4 3.5 7-7.4",
    "printing": "M9 6.5l8.5 5.5L9 17.5Z",
    "paused": "M9 7.5v9m6-9v9",
    "fault": "M12 6.5v7m0 3.8v.2",
    "waiting": "M12 6v6l4 2",
    "right": "m9 5 7 7-7 7",
    "left": "m15 5-7 7 7 7",
    "Pause": "M6 4h4v16H6zM14 4h4v16h-4z",
    "Stop": "M5 5h14v14H5z",
    "Resume": "M6 3v18l15-9z",
    "Adjust": "M3 6h4m4 0h10M3 18h10m4 0h4M7 3h4v6H7zM13 15h4v6h-4z",
}


def text(x, y, label, size=16, fill=FG, anchor="start", bold=False):
    label = html.escape("".join(c for c in str(label).replace("\xa0", " ") if c.isprintable()))
    return f'<text x="{x}" y="{y}" font-size="{size}" fill="{fill}" font-weight="{700 if bold else 500}" text-anchor="{anchor}">{label}</text>'


def rect(x, y, w, h, fill, r=0):
    return f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{r}" fill="{fill}"/>'


def icon(name, x, y, size, fill):
    return f'<path d="{PATH[name]}" transform="translate({x},{y}) scale({size / 24})" stroke="{fill}" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" fill="none"/>'


# The header sits between the last and first entries, outside the item count.
BACK = -1


def turn(index, delta, count, with_back=True):
    if not with_back:
        return (index + delta) % count
    return (index + 1 + delta) % (count + 1) - 1


def back_arrow(selected):
    return (rect(3, 4, 26, 27, ACC, 6) if selected else "") + icon("left", 4, 5, 24, BG if selected else DIM)


def clip(s, n):
    s = str(s or "—")
    return s if len(s) <= n else s[: n - 1] + "…"


def get_data(fan=None, *, z_save=False):
    c = http.client.HTTPConnection("127.0.0.1", 7125, timeout=1.1)
    try:
        query = QUERY + "&virtual_sdcard=is_active" + ("&" + quote(fan, safe="") + "=speed" if fan else "")
        if z_save:
            query += "&gcode=commands&configfile=settings,save_config_pending,save_config_pending_items"
        c.request("GET", query)
        res = c.getresponse()
        if res.status != 200:
            raise ValueError("Moonraker")
        data = json.loads(res.read(1048576))["result"]["status"]
        variables = data.get("save_variables", {}).get("variables", {})
        data["save_variables"] = {"variables": {"bed_surfaces": variables.get("bed_surfaces")}}
        return data
    finally:
        c.close()


class Status:
    def __init__(self):
        self.last = (0, {})
        self.fast_until = 0
        threading.Thread(target=self.poll, daemon=True).start()

    def poll(self):
        while True:
            try:
                self.last = (time.monotonic(), get_data())
            except Exception:
                self.last = (0, {})
            time.sleep(0.15 if time.monotonic() < self.fast_until else 0.85)

    def read(self):
        stamp, data = self.last
        return data if time.monotonic() - stamp < 3 else {}


def channel(data, name):
    return data.get("AFC_lane " + name, {})


def lane_id(data, name):
    if name not in LANES:
        return "—"
    return f"Lane {name[-1]} · {clip(channel(data, name).get('map'), 4)}"


def lane_state(x):
    if not x:
        return "No data"
    if x.get("tool_loaded"):
        return "In tool"
    if x.get("load") and x.get("prep"):
        return "Ready" if x.get("loaded_to_hub") else "In lane"
    return "Check" if x.get("load") or x.get("prep") else "Empty"


def changes(a):
    total = a.get("number_of_toolchanges")
    done = a.get("current_toolchange")
    if not isinstance(total, int) or total <= 0 or not isinstance(done, int) or not 0 <= done <= total:
        return "AFC —"
    return ("AFC changes " if total < 1000 else "AFC ") + f"{done}/{total}"


def lane_lock(d, name):
    a = d.get("AFC", {})
    x = channel(d, name)
    current = a.get("current_load")
    if not x or d.get("webhooks", {}).get("state") != "ready" or set(a.get("lanes") or []) != set(LANES):
        return "AFC unavailable"
    if (
        d.get("print_stats", {}).get("state") not in ("standby", "complete", "cancelled")
        or d.get("pause_resume", {}).get("is_paused") is not False
        or d.get("idle_timeout", {}).get("state") not in ("Idle", "Ready")
    ):
        return "Read only"
    if a.get("error_state") is not False:
        return "Check AFC error"
    if a.get("bypass_state") is not False:
        return "Bypass active"
    if a.get("current_state") != "Idle" or a.get("next_lane"):
        return "AFC busy"
    if current not in (*LANES, None, ""):
        return "Check active lane"
    if any(
        channel(d, n).get("name") != n or channel(d, n).get("tool_loaded") != (n == current) for n in LANES
    ):
        return "Check sensors"
    return ""


TOOL_COMMANDS = {"Load": "TOOL_LOAD", "Change": "CHANGE_TOOL", "Unload": "TOOL_UNLOAD"}


def tool_action(d, name):
    current = d["AFC"].get("current_load")
    if current == name:
        return "Unload"
    return "Change" if current else "Load"


def operations(d, name):
    """Use installed lanes only. Never infer tool numbers from physical position."""
    reason = lane_lock(d, name)
    if reason:
        return {}, reason
    x = channel(d, name)
    current = d["AFC"].get("current_load")
    if not x.get("prep") or not x.get("load"):
        return {}, "Lane not ready"
    if d.get("manual_probe", {}).get("is_active"):
        return {}, "Finish probing first"
    op = {}
    if set("xyz") <= set(d.get("toolhead", {}).get("homed_axes") or ""):
        action = tool_action(d, name)
        op[action] = TOOL_COMMANDS[action] + " LANE=" + name
    if current != name:
        op["Eject"] = "LANE_UNLOAD LANE=" + name
    return op, ("" if any(k != "Eject" for k in op) else "Home XYZ first")


def action_needing_home(d, name):
    # Only offer navigation here. Tool commands stay out of operations() until XYZ is homed.
    from kobra_ui.common import motion_block

    axes = d.get("toolhead", {}).get("homed_axes")
    if isinstance(axes, str) and not motion_block(d) and operations(d, name)[1] == "Home XYZ first":
        return tool_action(d, name)
    return None


def signature(d):
    a = d.get("AFC", {})
    return (
        a.get("current_load"),
        tuple(
            tuple(
                channel(d, n).get(k)
                for k in (
                    "map",
                    "material",
                    "color",
                    "spool_id",
                    "prep",
                    "load",
                    "tool_loaded",
                    "loaded_to_hub",
                )
            )
            for n in LANES
        ),
    )


PALETTE = (
    ("Black", "000000"),
    ("White", "FFFFFF"),
    ("Gray", "808080"),
    ("Silver", "C0C0C0"),
    ("Beige", "E2C79D"),
    ("Brown", "894B29"),
    ("Red", "FF0000"),
    ("Orange", "FF8000"),
    ("Yellow", "FFFF00"),
    ("Lime", "AAFF00"),
    ("Green", "00FF00"),
    ("Forest", "08783F"),
    ("Teal", "008080"),
    ("Cyan", "00FFFF"),
    ("Sky blue", "0099FF"),
    ("Blue", "0000FF"),
    ("Purple", "8000FF"),
    ("Pink", "FF479B"),
)
HEX = "0123456789ABCDEF"
LANE_EDIT_PAGES = ("Colors", "Custom HEX", "Digit", "Save color", "Material", "Save material")
MATERIALS = ("PLA", "PETG", "ABS", "ASA", "PLA+", "TPU", "PA", "PC", "PVA", "PLA-CF", "PETG-CF", "PA-CF")


def lane_color(x):
    value = str(x.get("color") or "").upper()
    return value[1:7] if re.fullmatch(r"#[0-9A-F]{6}(?:[0-9A-F]{2})?", value) else ""


def swatch(x, y, w, h, value, ink=DIM):
    s = rect(x, y, w, h, ink, 5) + rect(x + 1.5, y + 1.5, w - 3, h - 3, "#" + value if value else BOX, 4)
    if not value:
        s += text(x + w / 2, y + h / 2 + 5, "?", 15, FG, "middle", True)
    return s


def lane_material(x):
    return str(x.get("material") or "").strip().upper()


class LaneMaterial:
    def __init__(self, d, lane):
        self.lane = lane
        self.guard = signature(d)
        self.original = lane_material(channel(d, lane))
        self.code = self.original
        self.focus = MATERIALS.index(self.original) if self.original in MATERIALS else 0
        self.stamp = 0

    def items(self, page):
        if page == "Material":
            return MATERIALS
        return ("Back", "Save") if self.code != self.original else ("Back",)

    def draw(self, page, i):
        lane = "Lane " + self.lane[-1]
        if page == "Save material":
            s = text(160, 29, "Save material · " + lane + "?", 19, FG, "middle", True)
            for x, label, code in ((8, "Current", self.original), (178, "New", self.code)):
                s += text(x + 67, 61, label, 15, DIM, "middle") + rect(x, 72, 134, 50, BOX, 6)
                s += text(
                    x + 67, 103, clip(code or "Not set", 10), 17, ACC if x == 178 else FG, "middle", True
                )
            s += icon("right", 147, 84, 26, DIM)
            note = "Already set" if self.original == self.code else "AFC may update filament density"
            return s + text(160, 153, note, 14, DIM, "middle") + buttons(self.items(page), i)
        s = back_arrow(i == BACK) + text(34, 25, lane + " · Material", 18, FG, "start", True)
        for j, code in enumerate(MATERIALS):
            x = 6 + j % 3 * 104
            y = 42 + j // 3 * 41
            ink = BG if i == j else FG
            s += rect(x, y, 100, 37, ACC if i == j else BOX, 6)
            s += text(x + 50, y + 24, code, 15, ink, "middle", True)
            if code == self.original:
                s += rect(x + 32, y + 31, 36, 2, BG if i == j else ACC, 1)
        hint = "Back to " + lane if i == BACK else "Current · " + clip(self.original or "Not set", 18)
        return s + text(160, 228, hint, 15, DIM, "middle")


class LaneColor:
    def __init__(self, d, lane):
        self.lane = lane
        self.original = lane_color(channel(d, lane))
        self.code = self.original or "000000"
        self.guard = signature(d)
        self.focus = next((i for i, (_, c) in enumerate(PALETTE) if c == self.code), len(PALETTE))
        self.digit = 0
        self.stamp = 0

    def items(self, page):
        if page == "Colors":
            return (*[name for name, c in PALETTE], "Custom HEX")
        if page == "Custom HEX":
            return (*range(6), "Review")
        if page == "Digit":
            return tuple(HEX)
        return ("Back", "Save") if self.code != self.original else ("Back",)

    def draw(self, page, i):
        if page == "Save color":
            s = text(160, 29, "Save color · Lane " + self.lane[-1] + "?", 19, FG, "middle", True)
            for x, label, code in ((12, "Current", self.original), (175, "New", self.code)):
                s += text(x + 66, 57, label, 15, DIM, "middle") + swatch(x, 66, 133, 44, code)
                s += text(x + 66, 132, "#" + code if code else "Unknown", 16, FG, "middle", True)
            s += icon("right", 147, 75, 25, DIM)
            s += text(
                160,
                158,
                "Already set" if self.original == self.code else "Saves one solid color in AFC",
                14,
                DIM,
                "middle",
            )
            return s + buttons(self.items(page), i)
        title = "Lane " + self.lane[-1] + " · Color" if page == "Colors" else "Custom HEX"
        s = back_arrow(i == BACK) + text(34, 25, title, 18, FG, "start", True)
        s += text(
            308,
            25,
            "Back" if i == BACK else "#" + self.original if self.original else "Unknown",
            15,
            ACC if i == BACK else DIM,
            "end",
        )
        if page == "Colors":
            for j, (_, c) in enumerate(PALETTE):
                x = 7 + (j % 6) * 52
                y = 41 + (j // 6) * 42
                if j == i:
                    s += rect(x - 2, y - 2, 50, 40, ACC, 7) + rect(x + 1, y + 1, 44, 34, BG, 5)
                s += swatch(x + 4, y + 4, 38, 28, c, FG if j == i else DIM)
            name, code = PALETTE[i] if 0 <= i < len(PALETTE) else ("Custom", self.code)
            s += text(
                160, 186, "Discard changes" if i == BACK else name + "  ·  #" + code, 16, FG, "middle", True
            )
            sel = i == len(PALETTE)
            return (
                s
                + rect(6, 197, 308, 36, ACC if sel else BOX, 6)
                + text(160, 221, "Custom HEX", 16, BG if sel else FG, "middle", True)
            )
        editing = page == "Digit"
        code = self.code
        if editing and i != BACK:
            code = code[: self.digit] + HEX[i] + code[self.digit + 1 :]
        s += swatch(10, 42, 300, 58, code)
        s += text(15, 139, "#", 19, DIM)
        for j, c in enumerate(code):
            x = 36 + j * 46
            sel = i != BACK and j == (self.digit if editing else i)
            s += rect(x, 109, 42, 42, ACC if sel else BOX, 6) + text(
                x + 21, 138, c, 23, BG if sel else FG, "middle", True
            )
        hint = "Turn to edit · Press to keep" if editing else "Press a digit to edit"
        if i == BACK:
            hint = "Discard digit" if editing else "Back to palette"
        s += text(160, 180, hint, 15, FG, "middle")
        sel = not editing and i == 6
        return (
            s
            + rect(6, 196, 308, 36, ACC if sel else BOX, 6)
            + text(160, 220, "Review", 16, BG if sel else FG, "middle", True)
        )


AMBER = "#ffc363"


def status(d, job_error=False):
    state = d.get("webhooks", {}).get("state")
    job = d.get("print_stats", {}).get("state")
    if job_error or job == "error" or state in ("error", "shutdown", "disconnected"):
        return "fault", RED
    if state != "ready":
        return "waiting", DIM
    if job == "paused" or d.get("pause_resume", {}).get("is_paused"):
        return "paused", AMBER
    if job == "printing":
        return "printing", ACC
    return "ready", ACC


def badge(d, selected=False, job_error=False):
    shape, col = status(d, job_error)
    focus = rect(282, 2, 34, 34, ACC, 8) + rect(285, 5, 28, 28, BG, 6) if selected else ""
    return (
        focus
        + f'<circle cx="299" cy="19" r="10.5" stroke="{col}" stroke-width="2" fill="{BG}"/>'
        + icon(shape, 287, 7, 24, col)
    )


def connection(d, link, job_error=False, display=None):
    fast = display and link and len(link) >= 8
    timed = fast and len(link) >= 9
    if fast and display.mode:
        return display.draw(link)
    selected = fast and display.selected
    state = d.get("webhooks", {}).get("state", "Unknown")
    job = "error" if job_error else d.get("print_stats", {}).get("state", "Unknown")
    if job != "error" and d.get("pause_resume", {}).get("is_paused"):
        job = "paused"
    ip = duration = fps = reply = signal = "—"
    if link:
        ip, seconds, rate, ms = link[:4]
        if len(link) >= 5 and -127 <= link[4] < 0:
            signal = f"{link[4]} dBm"
        duration = f"{seconds // 3600:02}:{seconds // 60 % 60:02}:{seconds % 60:02}"
        fps = f"{rate:.1f} fps"
        reply = f"{ms} ms"
    s = (
        back_arrow(not selected)
        + text(35, 25, "Connection", 18, FG, "start", True)
        + badge(d, False, job_error)
    )
    rows = (
        ("Klipper", state.capitalize(), ACC if state == "ready" else RED),
        ("Print", job.capitalize(), status(d, job_error)[1]),
        ("Wi-Fi signal", signal, FG),
        ("S2 address", ip, FG),
        ("Connected for", duration, FG),
        ("Frame rate", fps, FG),
        ("Avg. response", reply, FG),
    )
    if fast:
        rows = rows[:5] + (("Link", fps + " · " + reply, FG),)
    pitch = 23 if timed else 28
    for i, (label, value, col) in enumerate(rows):
        y = 40 + pitch * i
        s += rect(6, y, 308, pitch - 2, BOX if i % 2 == 0 else BG, 5)
        base = y + (16 if timed else 19)
        s += text(15, base, label, 16, DIM) + text(304, base, value, 16, col, "end", True)
    if fast:
        actions = [("Display speed", f"{link[5]} MHz")]
        if timed:
            value = display.label(link[8])
            if len(link) >= 10 and link[8]:
                value += " · " + display.percent(link[9])
            actions.append(("Backlight", value))
        for i, (label, value) in enumerate(actions, 1):
            y = 207 - 30 * (len(actions) - i)
            ink = BG if selected == i else FG
            s += rect(6, y, 308, 28, ACC if selected == i else BOX, 6) + text(15, y + 20, label, 16, ink)
            s += text(282, y + 20, value, 16, ink, "end", True) + icon("right", 289, y + 5, 19, ink)
    return s


class DisplaySpeed:
    choices = (4, 8, 16, 20, 40)
    timers = (1, 2, 5, 10, 15, 30, 60, 0)
    levels = (0, 5, 10, 15, 20, 30, 50, 75)

    @staticmethod
    def percent(level):
        return f"{level}%" if level else "Off"

    @staticmethod
    def label(minutes):
        return f"{minutes} min" if minutes else "Never"

    def __init__(self):
        self.selected = 0
        self.light_command = 0
        self.mode = ""
        self.command = 0
        self.index = 0
        self.until = 0

    def leave(self):
        if self.mode == "trial":
            self.command = self.previous
        self.mode = ""
        self.selected = 0

    def expire(self):
        if self.mode == "trial" and time.monotonic() >= self.until:
            self.command = self.previous
            self.mode = "choose"
            self.index = BACK
            return True
        return False

    def handle(self, link, delta, tap):
        if not link or len(link) < 8:
            return False
        if self.mode == "backlight":
            if delta:
                self.index = turn(self.index, delta, 2)
            elif tap:
                if self.index == BACK:
                    self.mode = ""
                elif self.index == 0:
                    self.mode = "light"
                    self.index = self.timers.index(link[8])
                else:
                    self.mode = "brightness"
                    self.index = self.levels.index(link[9])
            return True
        if self.mode in ("light", "brightness"):
            brightness = self.mode == "brightness"
            choices = self.levels if brightness else self.timers
            if delta:
                self.index = turn(self.index, delta, len(choices))
            elif tap:
                if self.index != BACK:
                    value = choices[self.index]
                    self.light_command = 65 + value // 5 if brightness else 128 | value
                self.mode = "backlight" if len(link) >= 10 else ""
                self.index = int(brightness)
            return True
        if self.mode == "trial":
            if tap and link[5] == self.choices[self.index]:
                self.command = 128 | link[5]
                self.mode = ""
            return True
        if self.mode == "choose":
            if delta:
                self.index = turn(self.index, delta, len(self.choices))
            elif tap:
                if self.index == BACK:
                    self.mode = ""
                else:
                    self.previous = link[5]
                    self.command = self.choices[self.index]
                    self.until = time.monotonic() + 12
                    self.mode = "trial"
            return True
        if delta:
            self.selected = (self.selected + delta) % (3 if len(link) >= 9 else 2)
        elif tap:
            if not self.selected:
                return False
            if self.selected == 2 and len(link) >= 10:
                self.mode = "backlight"
                self.index = 0
                return True
            self.mode = "light" if self.selected == 2 else "choose"
            self.index = self.timers.index(link[8]) if self.selected == 2 else self.choices.index(link[5])
        return True

    def draw(self, link):
        current, draw10, kib = link[5:8]
        if self.mode == "backlight":
            s = back_arrow(self.index == BACK) + text(35, 25, "Backlight", 18, FG, "start", True)
            for j, (label, value) in enumerate(
                (("Idle timeout", self.label(link[8])), ("Idle brightness", self.percent(link[9])))
            ):
                y = 46 + j * 52
                ink = BG if self.index == j else FG
                s += rect(7, y, 306, 46, ACC if self.index == j else BOX, 7)
                s += (
                    text(17, y + 29, label, 17, ink)
                    + text(278, y + 29, value, 17, ink, "end", True)
                    + icon("right", 286, y + 13, 20, ink)
                )
            if link[8]:
                msg = "Turn or press to restore brightness" if link[9] else "Turn or press to wake"
                for x, label, level in ((16, "Active", 100), (172, "Idle", link[9])):
                    s += text(x, 174, label, 15, DIM) + text(
                        x + 132, 174, self.percent(level), 15, FG, "end", True
                    )
                    s += rect(x, 184, 132, 6, BOX, 3)
                    if level:
                        s += rect(x, 184, round(132 * level / 100), 6, ACC, 3)
                return s + text(160, 220, msg, 14, DIM, "middle")
            return (
                s
                + text(160, 181, "Always on at 100%", 16, ACC, "middle", True)
                + text(160, 210, "Set a timeout to use idle brightness", 14, DIM, "middle")
            )
        if self.mode in ("light", "brightness"):
            brightness = self.mode == "brightness"
            title = "Idle brightness" if brightness else "Idle timeout" if len(link) >= 10 else "Backlight"
            saved = link[9] if brightness else link[8]
            label = self.percent if brightness else self.label
            s = back_arrow(self.index == BACK) + text(35, 25, title, 18, FG, "start", True)
            s += text(308, 24, label(saved), 15, ACC, "end", True)
            hint = (
                "Brightness while idle"
                if brightness
                else "Dim after inactivity"
                if len(link) >= 10 and link[9]
                else "Turn off after inactivity"
            )
            s += text(10, 52, hint, 16, DIM)
            for j, value in enumerate(self.levels if brightness else self.timers):
                x, y = 7 + 156 * (j % 2), 62 + 38 * (j // 2)
                sel = self.index == j
                s += rect(x, y, 150, 34, ACC if sel else BOX, 6)
                s += text(x + 75, y + 23, label(value), 17, BG if sel else FG, "middle", True)
                if value == saved:
                    s += f'<circle cx="{x + 15}" cy="{y + 17}" r="4" fill="{BG if sel else ACC}"/>'
            hint = (
                "Press to save · 2 s preview"
                if brightness and self.index > 0
                else "Turn to choose · Press to save"
            )
            return s + text(160, 231, hint, 14, DIM, "middle")
        if self.mode == "trial":
            target = self.choices[self.index]
            secs = max(1, int(self.until - time.monotonic() + 1))
            s = text(160, 30, "Display test", 19, ACC, "middle", True)
            s += text(160, 80, f"{target} MHz", 33, FG, "middle", True)
            for j, col in enumerate((RED, "#ffcd67", ACC, "#71adff", FG)):
                s += rect(10 + 60 * j, 99, 58, 20, col, 2)
            s += text(160, 151, f"Revert in {secs} s", 17, DIM, "middle")
            return (
                s
                + rect(10, 177, 300, 49, ACC, 7)
                + text(
                    160, 208, "Press to keep" if current == target else "Switching…", 18, BG, "middle", True
                )
            )
        s = back_arrow(self.index == BACK) + text(35, 25, "Display speed", 18, FG, "start", True)
        s += text(309, 24, "SPI", 14, ACC, "end", True)
        s += text(11, 51, f"{draw10 / 10:.1f} updates/s  ·  {kib} KiB/s", 15, DIM)
        for j, v in enumerate(self.choices):
            y = 62 + 30 * j
            sel = self.index == j
            s += rect(6, y, 308, 28, ACC if sel else BOX, 5) + text(
                15, y + 20, f"{v} MHz", 16, BG if sel else FG
            )
            note = "Active" if v == current else "Recovery" if v == 4 else "Test"
            s += text(302, y + 20, note, 14, BG if sel else DIM, "end")
        return s + text(160, 231, "Test for 12 s · Hold to cancel", 14, DIM, "middle")


def header(d, selected=False):
    s = rect(0, 0, 320, 38, "#152130")
    for key, x, pic in (("extruder", 8, "nozzle"), ("heater_bed", 152, "bed")):
        h = d.get(key, {})
        t = h.get("temperature")
        goal = h.get("target")
        s += icon(pic, x, 8, 22, ACC) + text(
            x + 27, 25, "—" if t is None else f"{t:.0f}°", 18, FG, "start", True
        )
        s += text(x + 80, 25, "/ " + (f"{goal:.0f}°" if goal else "—"), 13, DIM)
    return s + rect(144, 8, 1, 22, "#354459") + badge(d, selected)


def job_view(panel, d, items, cursor):
    ps = d["print_stats"]
    paused = ps["state"] == "paused"
    col = AMBER if paused else ACC
    s = (
        header(d, cursor == BACK)
        + rect(10, 52, 8, 8, col, 4)
        + text(24, 62, "Paused" if paused else "Printing", 15, col)
    )
    s += text(310, 62, clip(ps.get("filename", "").split("/")[-1], 18), 13, DIM, "end")
    progress = max(0, min(1, float(panel.progress or 0)))
    eta = panel.labels["time_left"].get_text().split("|")[0].strip() or "—"
    units = re.findall(r"(\d+)\s*([dhms])", eta.lower())
    if units:
        eta = " ".join(num + unit for num, unit in units[:2])
        if len(units) == 1 and units[0][1] == "m":
            eta = units[0][0] + " min"
    s += text(10, 99, clip(eta, 11), 24 if len(eta) < 8 else 17, FG, "start", True)
    s += text(225, 98, "left", 15, DIM, "end") + text(
        310, 99, f"{int(progress * 100)}%", 25, ACC, "end", True
    )
    s += rect(10, 111, 300, 10, "#354459", 5) + rect(10, 111, round(300 * progress), 10, ACC, 5)
    meta = ps.get("info") or {}
    layer = panel.labels["layer"].get_text().strip()
    if meta.get("current_layer") is not None:
        layer = str(meta["current_layer"]) + "/" + str(meta.get("total_layer") or "—")
    label = "Layer " + clip(layer.replace(" ", ""), 12)
    s += text(10, 148, label, 13 if len(label) > 13 else 15)
    a = d.get("AFC", {})
    if AFC:
        s += text(
            310,
            148,
            "AFC error" if a.get("error_state") else changes(a),
            15,
            RED if a.get("error_state") else DIM,
            "end",
        )
    for i, name in enumerate(items):
        x = 6 + i * 104
        col = RED if i == 2 else ACC
        ink = BG if i == cursor else RED if i == 2 else FG
        s += (
            rect(x, 170, 100, 64, col if i == cursor else BOX, 8)
            + icon(name, x + 38, 177, 24, ink)
            + text(x + 50, 224, name, 15, ink, "middle", True)
        )
    return s


def channel_view(d, name, msg, items, cursor):
    x = channel(d, name)
    s = back_arrow(cursor == 0) + text(35, 25, lane_id(d, name), 18, FG, "start", True)
    s += text(308, 25, lane_state(x), 15, FG, "end")
    color = lane_color(x)
    for j, label in enumerate(("Color", "Material"), 1):
        left = 6 + (j - 1) * 156
        active = label in items
        sel = active and cursor == j
        ink = BG if sel else FG if active else DIM
        s += rect(left, 40, 152, 64, ACC if sel else BOX, 7)
        s += text(left + 10, 61, label, 14, BG if sel else DIM)
        if active:
            s += icon("right", left + 126, 47, 16, ink)
        if j == 1:
            s += swatch(left + 10, 71, 22, 22, color, ink) + text(
                left + 40, 88, "#" + color if color else "Not set", 15, ink, "start", True
            )
        else:
            s += text(left + 10, 89, clip(x.get("material") or "Not set", 12), 16, ink, "start", True)
    # HTLF mirrors the load switch into prep. The hub flag can outlive a removed spool.
    if "HTLF " + str(x.get("unit")) in (d.get("AFC", {}).get("units") or ()):
        detected = bool(x.get("load"))
        s += text(9, 129, "Filament detected" if detected else "No filament", 14, ACC if detected else DIM)
        if detected:
            at_hub = x.get("loaded_to_hub")
            s += text(153, 129, "At hub +" if at_hub else "At hub –", 14, ACC if at_hub else DIM)
    else:
        for j, (label, k) in enumerate((("Prep", "prep"), ("Load", "load"), ("Hub", "loaded_to_hub"))):
            s += text(9 + j * 76, 129, label + (" +" if x.get(k) else " –"), 14, ACC if x.get(k) else DIM)
    weight = x.get("weight")
    s += text(309, 129, f"≈ {weight:.0f} g" if weight and weight > 0 else "— g", 14, DIM, "end")
    actions = items[3:]
    hint = msg or (
        "Select an option"
        if cursor == 0
        else "Edit lane " + items[cursor].lower()
        if cursor < 3
        else "Press to review"
    )
    s += text(160, 157, clip(hint, 32), 14, DIM, "middle")
    if actions:
        return s + buttons(actions, cursor - 3)
    return s + text(160, 207, "Use the arrow to return", 14, DIM, "middle")


def buttons(items, cursor):
    s = ""
    width = 308 / len(items)
    for j, label in enumerate(items):
        x = 6 + j * width
        s += rect(x + 2, 170, width - 4, 59, ACC if j == cursor else BOX, 7)
        s += text(
            x + width / 2, 205, label, 14 if len(items) > 2 else 16, BG if j == cursor else FG, "middle", True
        )
    return s


def render(page, d, items, cursor, panel, lane, op, msg):
    a = d.get("AFC", {})
    if page == "Waiting":
        return (
            badge(d, True)
            + text(160, 115, "Updating printer status…", 18, ACC, "middle", True)
            + text(160, 145, "Press for connection details", 14, DIM, "middle")
        )
    if page == "Job":
        return job_view(panel, d, items, cursor)
    if page == "Lane":
        return channel_view(d, lane, msg, items, cursor)
    if page == "Home for AFC":
        return (
            text(160, 33, op + " · " + lane_id(d, lane), 18, ACC, "middle", True)
            + text(160, 76, "Home X, Y and Z first?", 21, FG, "middle", True)
            + text(160, 108, "Confirm " + op + " after homing.", 15, DIM, "middle")
            + text(
                160,
                150,
                "Press to home all axes" if cursor else "Turn right to select Home All",
                14,
                ACC,
                "middle",
            )
            + buttons(("Cancel", "Home All"), cursor)
        )
    if page == "Confirm":
        is_job = op in ("Pause", "Resume", "Stop")
        title = op + " print" if is_job else op + " · " + lane_id(d, lane)
        sub = d["print_stats"].get("filename", "").split("/")[-1] if is_job else "Filament movement"
        hint = "Press to " + op.lower() if cursor else "Turn right to select " + op
        return (
            text(160, 62, title + "?", 21, RED if op in ("Stop", "Eject") else FG, "middle", True)
            + text(160, 100, clip(sub, 27), 15, DIM, "middle")
            + text(160, 149, hint, 15, ACC, "middle", True)
            + buttons(("Back", op), cursor)
        )
    if page == "AFC":
        s = (
            back_arrow(cursor == BACK)
            + text(33, 25, "AFC", 18, FG, "start", True)
            + text(310, 25, clip(msg, 18), 14, DIM, "end")
        )
        for i, name in enumerate(LANES):
            x = channel(d, name)
            sel = i == cursor
            ink = BG if sel else FG if x.get("prep") else DIM
            y = 43 + i * 41
            s += rect(7, y, 306, 37, ACC if sel else BOX, 6) + swatch(14, y + 7, 23, 23, lane_color(x), ink)
            s += text(45, y + 24, "Lane " + name[-1], 15, ink, "start", True)
            s += text(111, y + 24, clip(x.get("map"), 4), 15, ink) + text(
                150, y + 24, clip(x.get("material"), 7), 14, ink
            )
            s += text(
                285, y + 24, lane_state(x), 14, ACC if x.get("tool_loaded") and not sel else ink, "end"
            ) + icon("right", 288, y + 10, 16, ink)
        nxt = a.get("next_lane")
        footer = (
            "Next " + lane_id(d, nxt)
            if nxt in LANES
            else changes(a)
            if d.get("print_stats", {}).get("state") in ("printing", "paused")
            else "Select a lane"
        )
        if cursor == BACK:
            footer = "Press to return"
        if a.get("error_state"):
            footer = "AFC error · Read alert"
        return s + text(160, 228, footer, 15, RED if a.get("error_state") else DIM, "middle")
    home = page == "Home"
    s = (
        header(d, cursor == BACK)
        if home
        else back_arrow(cursor == BACK) + text(34, 25, page, 19, FG, "start", True)
    )
    if not home and cursor == BACK:
        s += text(309, 24, "Back", 14, ACC, "end", True)
    if a.get("error_state"):
        s += rect(150, 3, 130, 32, BG, 5) + text(270, 25, "AFC error", 15, RED, "end", True)
    pitch = 28 if len(items) > 6 else 33
    start = max(0, min(cursor - 5, len(items) - 7))
    if len(items) > 7 and cursor != BACK and not a.get("error_state"):
        s += text(309, 24, f"{cursor + 1} / {len(items)}", 14, DIM, "end")
    for j, name in enumerate(items[start : start + 7], start):
        sel = j == cursor
        y = 42 + pitch * (j - start)
        ink = BG if sel else FG
        s += rect(6, y, 308, pitch - 2, ACC if sel else BOX if j % 2 else BG, 5)
        if home:
            s += icon(name, 15, y + 5, 21, ink)
        s += text(49 if home else 18, y + pitch // 2 + 6, name, 17, ink, "start", sel) + icon(
            "right", 286, y + pitch // 2 - 10, 19, ink
        )
    return s


class ListView:
    def __init__(self, status=None):
        from compact_panels import Submenus

        self.sub = Submenus(self)
        self.source = status or Status()
        self.link = None
        self.display = DisplaySpeed()
        self.lights = None
        self.surface = None
        self.last = None
        self.context = None
        self.classic = None
        self.page = "Home"
        self.index = 0
        self.route = []
        self.lane = LANES[0] if AFC else None
        self.op = ""
        self.guard = None
        self.identity = None
        self.busy = False
        self.lane_editor = None
        self.edit_ticket = None
        self.homing_ticket = None
        self.edit_note = ""
        self.edit_until = 0
        self.stamp = 0
        self.blocked_until = 0
        self.pending_status = ""
        self.pending_until = 0
        self.root = None

    def hide(self):
        if self.surface:
            self.surface.hide()
        self.identity = None
        self.last = None

    def dialog_mapped(self, widget, win):
        # A delayed GTK dialog can appear between two encoder packets. Wait
        # for KlipperScreen to register it, then keep the last themed frame
        # in front until Submenus renders the dialog on the next packet.
        if isinstance(widget, Gtk.Dialog) and self.surface.get_mapped():
            GLib.idle_add(self.cover_dialog, widget, win, priority=GLib.PRIORITY_HIGH_IDLE)
        return True

    def cover_dialog(self, dialog, win):
        if (
            dialog in win.dialogs
            and dialog.get_mapped()
            and self.surface.get_mapped()
            and not self.classic
            and not win.screensaver.is_showing
        ):
            self.surface.get_window().raise_()
        return False

    def draw(self, win, body):
        if self.last == body:
            return
        svg = f'<svg xmlns="http://www.w3.org/2000/svg" width="480" height="360" viewBox="0 0 320 240" font-family="DejaVu Sans">{rect(0, 0, 320, 240, BG)}{body}</svg>'
        loader = GdkPixbuf.PixbufLoader.new_with_type("svg")
        loader.write(svg.encode())
        loader.close()
        if self.surface is None:
            self.surface = Gtk.Window(type=Gtk.WindowType.POPUP)
            self.surface.set_accept_focus(False)
            self.surface.set_transient_for(win)
            self.image = Gtk.Image()
            self.surface.add(self.image)
            self.surface.move(0, 0)
            hook = GObject.add_emission_hook(Gtk.Widget, "map", self.dialog_mapped, win)
            self.surface.connect("destroy", lambda *_: GObject.remove_emission_hook(Gtk.Widget, "map", hook))
        self.image.set_from_pixbuf(loader.get_pixbuf())
        self.surface.show_all()
        self.last = body

    def push(self, key, index=0):
        self.route.append((self.page, self.index))
        self.page, self.index = key, index

    def pop(self):
        if self.route:
            self.page, self.index = self.route.pop()

    def home(self, key):
        if self.page == "Lights brightness":
            self.lights.live = None
        self.route = []
        self.page = key
        self.index = 0
        self.guard = None

    def return_home(self, win, classic=False):
        """Navigate only. Never call a printer panel's home() or accept a dialog."""
        if not win._cur_panels or win._cur_panels[0] not in ("main_menu", "job_status", "splash_screen"):
            return
        root = win._cur_panels[0]
        for dialog in reversed(list(win.dialogs)):
            if not isinstance(dialog, Gtk.Dialog) or getattr(
                getattr(dialog, "_kobra_job", None), "busy", False
            ):
                return
            for response in (Gtk.ResponseType.CANCEL, Gtk.ResponseType.NO, Gtk.ResponseType.CLOSE):
                btn = dialog.get_widget_for_response(response)
                if btn and btn.get_visible() and btn.is_sensitive():
                    dialog.response(response)
                    break
            if dialog in win.dialogs:
                return
        if win.dialogs:
            return
        if win.popup_message:
            win.close_popup_message()
        self.sub.leave()
        self.sub.saved.clear()
        self.sub.job = None
        self.lane_editor = None
        self.edit_until = 0
        self.op = ""
        self.classic = root if classic else None
        self.context = None
        self.home("Job" if root == "job_status" else "Home")
        # Keep the last themed frame mapped while GTK unwinds its panel stack.
        self.identity = None
        if classic:
            self.hide()
        # Some cached panels retain their own submenu independently of the GTK stack.
        for name in reversed(win._cur_panels[1:]):
            p = win.panels[name]
            if name == "gcodes" and getattr(p, "showing_rename", False):
                p.hide_rename()
            if name == "bed_mesh" and getattr(p, "show_create", False):
                p.remove_create()
            menu = getattr(p, "menu", None)
            if isinstance(menu, list) and hasattr(p, "unload_menu"):
                while len(menu) > 1 and menu[-2] in p.labels:
                    depth = len(menu)
                    p.unload_menu()
                    if len(menu) >= depth:
                        break
        if len(win._cur_panels) > 1 or win.keyboard:
            win._menu_go_back(home=True)
        if root == "job_status" and not win.dialogs and not classic:
            p = win.panels[root]
            if getattr(p, "can_close", False) and p.state in ("complete", "cancelled", "error"):
                p.close_panel()
        return (
            not classic
            and not win.dialogs
            and not win.popup_message
            and tuple(win._cur_panels) in (("main_menu",), ("job_status",), ("splash_screen",))
        )

    def data(self, d, job, panel=None):
        a = d.get("AFC", {})
        if self.page == "Waiting":
            return ("Connection",), ""
        if self.page == "Connection":
            return ("Back",), ""
        if self.page == "Home":
            return HOME, ""
        if self.page == "Job":
            return ("Resume" if job == "paused" else "Pause", "Adjust", "Stop"), ""
        if self.page == "More":
            printer = getattr(panel, "_printer", None)
            if printer and not printer.config_section_exists("bed_mesh"):
                return tuple(item for item in MORE if item != "Bed mesh"), ""
            return MORE, ""
        if self.page == "Adjust":
            return ADJUST, ""
        if self.page.startswith("Lights"):
            return self.lights.items(self), ""
        if self.page == "Confirm":
            return ("Back", "Confirm"), ""
        if self.page == "Home for AFC":
            return ("Back", "Home All"), ""
        if self.page in LANE_EDIT_PAGES:
            return self.lane_editor.items(self.page), ""
        if self.page == "AFC":
            msg = "Read only" if job else "Idle"
            if a.get("current_state") != "Idle":
                msg = str(a.get("current_state") or "No data")
            if self.busy:
                msg = "In progress"
            elif time.monotonic() < self.pending_until:
                msg = self.pending_status
            return LANES, msg
        ops, msg = operations(d, self.lane)
        if job:
            ops, msg = {}, "Read only"
        if self.busy:
            ops, msg = {}, ("Homing X, Y and Z…" if self.homing_ticket else "Action in progress")
        if not job and not self.busy and not lane_lock(d, self.lane):
            action = action_needing_home(d, self.lane) if msg == "Home XYZ first" else None
            if action:
                return ("Back", "Color", "Material", action, *ops), (
                    self.edit_note
                    if time.monotonic() < self.edit_until
                    else "Select " + action + " to home XYZ first"
                )
            if time.monotonic() < self.edit_until:
                msg = self.edit_note
            elif msg == "Home XYZ first":
                msg = "Home XYZ for tool changes"
            elif msg == "Lane not ready":
                msg = "Edit color or material"
            return ("Back", "Color", "Material", *ops), msg
        return ("Back", *ops), msg

    def close_editor(self, note):
        while self.page in LANE_EDIT_PAGES:
            self.pop()
        self.index = 0
        self.lane_editor = None
        self.edit_note = note
        self.edit_until = time.monotonic() + 5

    def save_lane_field(self, win):
        draft = self.lane_editor
        lane, code = draft.lane, draft.code
        if lane not in LANES or code == draft.original:
            return
        if isinstance(draft, LaneMaterial) and self.page == "Save material" and code in MATERIALS:
            label, read_value, summary = "Material", lane_material, code
            script = f"SET_MATERIAL LANE={lane} MATERIAL={code}"
        elif isinstance(draft, LaneColor) and self.page == "Save color" and re.fullmatch("[0-9A-F]{6}", code):
            label, read_value, summary = "Color", lane_color, "#" + code
            script = f"SET_COLOR LANE={lane} COLOR={code}"
        else:
            return
        self.close_editor("")
        self.busy = True
        ticket = self.edit_ticket = object()

        def finish(note):
            if self.edit_ticket == ticket:
                self.edit_ticket = None
                self.busy = False
                if self.lane == lane:
                    self.edit_note = note
                    self.edit_until = time.monotonic() + 5
            return False

        def read(callback):
            def worker():
                try:
                    fresh = get_data()
                except Exception:
                    fresh = {}
                GLib.idle_add(callback, fresh)

            threading.Thread(target=worker, daemon=True).start()

        def checked(fresh, attempt=0):
            if self.edit_ticket != ticket:
                return False
            if read_value(channel(fresh, lane)) == code:
                return finish(label + " saved · " + summary)
            if attempt >= 2:
                return finish("Check AFC · Not verified")

            def retry():
                if self.edit_ticket == ticket:
                    read(lambda d: checked(d, attempt + 1))
                return False

            GLib.timeout_add(300, retry)
            return False

        def ack(reply, *_):
            if self.edit_ticket != ticket:
                return False
            if not isinstance(reply, dict) or "error" in reply or "result" not in reply:
                return finish(label + " update failed")
            self.source.fast_until = time.monotonic() + 2
            read(checked)
            return False

        def send(fresh):
            if self.edit_ticket != ticket:
                return False
            if (
                lane_lock(fresh, lane)
                or signature(fresh) != draft.guard
                or self.page != "Lane"
                or self.lane != lane
                or not self.identity
                or tuple(win._cur_panels) != ("main_menu",)
                or win.dialogs
                or win.popup_message
                or win.keyboard
            ):
                return finish(label + " update canceled")
            try:
                if not win._ws.api.gcode_script(script, ack):
                    finish("AFC unavailable")
            except Exception:
                finish("AFC unavailable")
            return False

        GLib.timeout_add_seconds(8, finish, "Check AFC · No reply")
        read(send)

    def report(self, msg):
        self.pending_status = msg
        self.pending_until = time.monotonic() + 5

    def home_for_afc(self, win):
        lane, guard, action = self.lane, self.guard, self.op
        self.pop()
        self.index = 0
        self.busy = True
        ticket = self.homing_ticket = object()

        def finish(note, verified=None):
            if self.homing_ticket is not ticket:
                return False
            self.homing_ticket = None
            self.busy = False
            if self.page == "Lane" and self.lane == lane:
                self.edit_note = note
                self.edit_until = time.monotonic() + 5
                self.identity = None
                self.index = self.data(verified, None)[0].index(action) if verified else 0
            return False

        def check_position():
            if self.homing_ticket is not ticket:
                return False
            current = self.source.read()
            if not current:
                return True
            if signature(current) != guard:
                return finish("Lane changed · Check AFC")
            if action in operations(current, lane)[0]:
                return finish("XYZ homed · Press to review", current)
            return True

        def ack(reply, *_):
            if self.homing_ticket is not ticket:
                return False
            if not isinstance(reply, dict) or "error" in reply or "result" not in reply:
                return finish("Homing failed · Check Klipper")
            self.source.fast_until = time.monotonic() + 4
            GLib.timeout_add(200, check_position)
            GLib.timeout_add_seconds(10, finish, "Check homing and AFC status")
            return False

        def send(fresh):
            if self.homing_ticket is not ticket:
                return False
            if (
                action not in TOOL_COMMANDS
                or action_needing_home(fresh, lane) != action
                or signature(fresh) != guard
                or self.page != "Lane"
                or self.lane != lane
                or not self.identity
                or tuple(win._cur_panels) != ("main_menu",)
                or win.dialogs
                or win.popup_message
                or win.keyboard
            ):
                return finish("Homing canceled · Check status")
            try:
                if not win._ws.api.gcode_script("G28", ack):
                    finish("Klipper unavailable")
            except Exception:
                finish("Klipper unavailable")
            return False

        def validate():
            try:
                fresh = get_data()
            except Exception:
                fresh = {}
            GLib.idle_add(send, fresh)

        GLib.timeout_add_seconds(120, finish, "Homing unverified · Check XYZ")
        threading.Thread(target=validate, daemon=True).start()

    def execute(self, win):
        # Recheck the GTK response after reading the latest printer state.
        lane, op, guard = self.lane, self.op, self.guard
        self.home("Home")
        self.index = HOME.index("AFC")
        self.push("AFC", LANES.index(lane))
        self.busy = True

        def finish(response, *_):
            self.busy = False
            self.report("AFC failed" if "error" in response else "Checking status")
            self.blocked_until = time.monotonic() + 1.8
            return False

        def send(fresh):
            script = operations(fresh, lane)[0].get(op)
            if (
                not script
                or signature(fresh) != guard
                or self.page != "AFC"
                or not self.identity
                or tuple(win._cur_panels) != ("main_menu",)
                or win.dialogs
                or win.popup_message
                or win.keyboard
            ):
                self.busy = False
                self.report("Action canceled")
                return False
            try:
                if not win._ws.api.gcode_script(script, finish):
                    finish({"error": True})
            except Exception:
                finish({"error": True})
            return False

        def validate():
            try:
                fresh = get_data()
            except Exception:
                fresh = {}
            GLib.idle_add(send, fresh)

        threading.Thread(target=validate, daemon=True).start()

    def activate(self, win, panel, d, job, choice):
        if choice == "Back":
            self.pop()
        elif self.page.startswith("Lights"):
            self.lights.activate(self, choice)
        elif choice == "Lights":
            from kobra_ui.wled import Lights

            if not self.lights or not (self.lights.busy or self.lights.live):
                self.lights = Lights(sys.modules[__name__])
            self.push("Lights")
        elif choice == "Connection":
            self.push("Connection")
        elif self.page == "Lane" and choice in ("Color", "Material"):
            editor = LaneColor if choice == "Color" else LaneMaterial
            self.lane_editor = editor(d, self.lane)
            self.push("Colors" if choice == "Color" else "Material", self.lane_editor.focus)
        elif self.page == "Material" and choice in MATERIALS:
            self.lane_editor.code = choice
            self.lane_editor.stamp = time.monotonic()
            self.push("Save material")
        elif self.page == "Colors" and choice == "Custom HEX":
            self.push("Custom HEX")
        elif self.page == "Custom HEX" and choice != "Review":
            self.lane_editor.digit = choice
            self.push("Digit", HEX.index(self.lane_editor.code[choice]))
        elif self.page == "Digit":
            j = self.lane_editor.digit
            self.lane_editor.code = self.lane_editor.code[:j] + choice + self.lane_editor.code[j + 1 :]
            self.pop()
            self.index = j + 1
        elif self.page in ("Colors", "Custom HEX"):
            if self.page == "Colors":
                self.lane_editor.code = PALETTE[self.index][1]
            self.lane_editor.stamp = time.monotonic()
            self.push("Save color")
        elif self.page in ("Save color", "Save material") and choice == "Save":
            self.save_lane_field(win)
        elif self.page == "Lane" and choice in TOOL_COMMANDS and choice == action_needing_home(d, self.lane):
            self.op = choice
            self.guard = signature(d)
            self.stamp = time.monotonic()
            self.push("Home for AFC")
        elif self.page == "Home for AFC" and choice == "Home All":
            self.home_for_afc(win)
        elif choice == "Z offset":
            self.sub.zjob = True
        elif self.page == "Confirm":
            if job:
                cmd = {"Pause": "pause", "Resume": "resume", "Stop": "cancel"}[self.op]
                self.pop()
                btn = panel.buttons[cmd]
                if btn.get_mapped() and btn.is_sensitive():
                    btn.clicked()
            else:
                self.execute(win)
        elif self.page == "AFC":
            self.edit_until = 0
            self.lane = choice
            self.push("Lane")
            if d.get("AFC", {}).get("error_state"):
                note = d["AFC"].get("message") or {}
                win.show_popup_message(str(note.get("message") or "Check the AFC before continuing")[:240], 2)
        elif choice == "AFC":
            current = d.get("AFC", {}).get("current_load")
            self.push("AFC", LANES.index(current) if current in LANES else 0)
        elif choice in ("More", "Adjust"):
            self.push(choice)
        elif self.page in ("Job", "Lane"):
            if self.page == "Job" and choice == "Stop":
                btn = panel.buttons["cancel"]
                if getattr(btn, "_kb_action", "") == "cancel":
                    if btn.get_mapped() and btn.is_sensitive():
                        btn.clicked()
                    return
            self.op = choice
            self.guard = signature(d)
            self.stamp = time.monotonic()
            self.push("Confirm")
        elif choice == "All panels":
            win._go_to_submenu(None, "more")
        elif choice in ("All controls", "Fine tune"):
            panel.buttons["control" if choice == "All controls" else "fine_tune"].clicked()
        elif choice in PANELS:
            win.show_panel(PANELS[choice], choice)

    def process(self, win, ctrl, packet):
        stack = tuple(win._cur_panels)
        root = stack[0] if stack else None
        if root != self.root:
            self.root = root
            self.classic = None
            self.context = None
        if len(stack) != 1 or root not in ("main_menu", "job_status") or self.classic:
            self.hide()
            return None
        panel = win.panels[root]
        d = self.source.read()
        ps = d.get("print_stats", {})
        job = ps.get("state") if root == "job_status" else None
        waiting = (
            not d
            or (root == "job_status" and (job not in ("printing", "paused") or panel.state != job))
            or (root == "main_menu" and ps.get("state") in ("printing", "paused"))
        )
        key = (root, job, ps.get("filename") if job else None, panel, waiting)
        if key != self.context:
            details = self.page == "Connection"
            self.context = key
            self.home("Waiting" if waiting else "Job" if job else "Home")
            if details:
                if not waiting:
                    self.index = BACK
                self.push("Connection")
            self.identity = None
        now = time.monotonic()
        if self.page in LANE_EDIT_PAGES:
            if job or lane_lock(d, self.lane) or signature(d) != self.lane_editor.guard:
                self.close_editor("AFC changed · Try again")
                self.identity = None
            elif self.page in ("Save color", "Save material") and (
                not self.identity or now - self.lane_editor.stamp > 20
            ):
                self.pop()
                self.identity = None
        if self.page == "Home for AFC" and (
            not self.identity
            or now - self.stamp > 12
            or job
            or signature(d) != self.guard
            or action_needing_home(d, self.lane) != self.op
        ):
            self.pop()
            self.index = 0
            self.identity = None
        if self.page == "Confirm" and (
            not self.identity
            or now - self.stamp > 12
            or (not job and (signature(d) != self.guard or self.op not in operations(d, self.lane)[0]))
        ):
            self.pop()
            self.index = 0
            self.identity = None
        items, msg = self.data(d, job, panel)
        ident = (key, self.page, items, self.lane, signature(d) if self.page in ("Lane", "AFC") else None)
        pos, short, long, token, errors = struct.unpack(">iBBBB", packet)
        delta = pos - ctrl.pos
        taps, backs = (short - ctrl.short) % 256, (long - ctrl.long) % 256
        bad = errors != ctrl.errors or taps + backs > 1
        ctrl.pos, ctrl.short, ctrl.long, ctrl.errors = pos, short, long, errors
        ctrl.context = ctrl.selected = None
        act = "idle"
        has_status = self.page in ("Home", "Job")
        has_arrow = bool(self.route) and (
            self.page.startswith("Lights")
            or self.page in ("More", "Adjust", "AFC", "Colors", "Custom HEX", "Digit", "Material")
        )
        if ident != self.identity or bad:
            if bad and self.page in ("Save color", "Save material", "Confirm", "Home for AFC"):
                self.index = 0
            if self.identity and self.page == "Lane" and self.identity[1] == "Lane":
                self.index = 0
            if not (has_arrow or has_status) or self.index != BACK:
                self.index %= len(items)
            ctrl.reset()
            act = "focus"
        elif (
            self.page == "Connection"
            and not backs
            and (delta or (taps and token == ctrl.token))
            and self.display.handle(self.link, delta, taps)
        ):
            ctrl.reset()
            act = "display"
        elif delta:
            if self.page == "Lights brightness":
                self.index = self.lights.turn_level(self.index, delta)
            else:
                self.index = turn(self.index, delta, len(items), has_arrow or has_status)
            ctrl.reset()
            act = "focus"
        elif token == ctrl.token and (backs or taps):
            go_back = backs or (has_arrow and self.index == BACK)
            if go_back:
                if self.page == "Lights brightness":
                    self.lights.finish_level(cancel=True)
                self.pop()
            elif has_status and self.index == BACK:
                self.push("Connection")
            elif not (
                not job and self.page in ("Lane", "Confirm") and self.index > 0 and now < self.blocked_until
            ):
                self.activate(win, panel, d, job, items[self.index])
            ctrl.reset()
            act = "back" if go_back else "select"
            if (
                self.classic
                or tuple(win._cur_panels) != stack
                or win.dialogs
                or win.popup_message
                or self.sub.zjob
            ):
                if self.classic:
                    self.hide()
                else:
                    self.identity = None
                return b"\0native"
            items, msg = self.data(d, job, panel)
            if self.index != BACK or self.page not in ("Home", "Job"):
                self.index %= len(items)
            ident = (key, self.page, items, self.lane, signature(d) if self.page in ("Lane", "AFC") else None)
        self.identity = ident
        self.draw(
            win,
            connection(d, self.link, display=self.display)
            if self.page == "Connection"
            else self.lights.draw(self, items)
            if self.page.startswith("Lights")
            else self.lane_editor.draw(self.page, self.index)
            if self.page in LANE_EDIT_PAGES
            else render(self.page, d, items, self.index, panel, self.lane, self.op, msg),
        )
        return bytes([ctrl.token]) + f"{act} lista {self.page} {self.index}".encode("ascii", "replace")
