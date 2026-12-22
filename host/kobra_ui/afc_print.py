"""Review a KlipperScreen print dialog against a local, reversible AFC draft."""

import json
import math
import re
import threading
from pathlib import Path

from compact_ui import (
    ACC,
    BACK,
    BG,
    BOX,
    DIM,
    FG,
    LANES,
    RED,
    back_arrow,
    buttons,
    channel,
    get_data,
    icon,
    operations,
    rect,
    text,
)
from gi.repository import GLib, Gtk

from .common import Row, fit, middle, readout, shown

TOOLS = tuple("T" + str(i) for i in range(len(LANES)))


def number(value):
    try:
        v = float(value)
        if math.isfinite(v) and v >= 0:
            return v
    except (ValueError, TypeError):
        pass
    return None


def grams(v):
    v = number(v)
    if not v:
        return "—"
    return (f"{v:.0f}" if v >= 100 else f"{v:.1f}" if v >= 1 else f"{v:.2f}") + " g"


def seq(a):
    if isinstance(a, str):
        try:
            a = json.loads(a) if a.startswith("[") else a.split(";")
        except ValueError:
            return []
    return a if isinstance(a, list) else []


def color(c):
    return str(c)[:7].upper() if re.fullmatch(r"#[0-9a-fA-F]{6}(?:[0-9a-fA-F]{2})?", str(c)) else ""


def chip(x, y, c, ink):
    c = color(c)
    return (
        rect(x, y, 22, 22, ink, 6)
        + rect(x + 1.5, y + 1.5, 19, 19, c or BOX, 5)
        + ("" if c else text(x + 11, y + 16, "?", 14, FG, "middle", True))
    )


def lane_label(lane):
    return "Lane " + lane[-1] if lane in LANES else "Unmapped"


def mapping(d):
    m = {channel(d, n).get("map"): n for n in LANES}
    return m if set(m) == set(TOOLS) else {}


def exchange(m, t, n):
    other = next(k for k, v in m.items() if v == n)
    return {**m, t: n, other: m[t]}


def plan(old, new):
    if (
        set(old) != set(TOOLS)
        or set(new) != set(TOOLS)
        or set(new.values()) != set(LANES)
        or set(old.values()) != set(LANES)
    ):
        raise ValueError("Invalid AFC map")
    result = []
    for t in TOOLS:
        if old[t] != new[t]:
            old = exchange(old, t, new[t])
            result.append((f"SET_MAP LANE={new[t]} MAP={t}", old))
    return result


def sensors(d):
    return tuple(
        tuple(
            channel(d, n).get(k)
            for k in ("name", "prep", "load", "tool_loaded", "material", "color", "weight", "spool_id")
        )
        for n in LANES
    )


def stamp(path):
    stat = path.stat()
    return (stat.st_ino, stat.st_size, stat.st_mtime_ns)


def read_job(path, meta):
    before = stamp(path)
    if before[1] != meta.get("size") or abs(before[2] / 1e9 - float(meta["modified"])) > 0.001:
        raise ValueError("File changed")
    weights = seq(meta.get("filament_weights"))
    colors = seq(meta.get("filament_colors")) or seq(meta.get("extruder_colors"))
    mats = seq(meta.get("filament_type"))
    ids = {i for i, v in enumerate(weights) if number(v)}
    for val in seq(meta.get("referenced_tools")):
        if re.fullmatch(r"[Tt]?\d+", str(val)):
            ids.add(int(str(val).lstrip("Tt")))
    # Older Orca metadata often has no referenced_tools. Read commands, never execute them.
    with path.open("rb") as stream:
        for raw in stream:
            if not raw.startswith((b"T", b"t", b"S", b"s", b" ", b"\t")):
                continue
            line = raw.partition(b";")[0].strip().upper()
            if line.startswith(b"START_PRINT "):
                first = re.search(rb"\bTOOL=(\d+)\b", line)
                ids.add(int(first[1]) if first else 0)  # default in 00-print-core.cfg
            elif line.startswith(b"T"):
                tool = re.match(rb"T(\d+)(?:\s|$)", line)
                if tool:
                    ids.add(int(tool[1]))
            if line.startswith((b"SET_MAP ", b"RESET_AFC_MAPPING")):
                raise ValueError("Embedded tool map")
    if not ids or max(ids) >= len(TOOLS) or before != stamp(path):
        raise ValueError("Check tool data")
    tools = {}
    for i in sorted(ids):
        mat = mats[i] if i < len(mats) else mats[0] if len(mats) == 1 else ""
        tools[TOOLS[i]] = (
            color(colors[i]) if i < len(colors) else "",
            str(mat or "").strip(),
            number(weights[i]) if i < len(weights) else None,
        )
    return before, tools


class JobReview:
    def __init__(self, p, filename, dialog):
        self.dialog = dialog
        self.filename = filename
        self.title = filename.rsplit("/", 1)[-1].rsplit(".", 1)[0]
        self.title = re.sub(r"_Generic Klipper Printer_[0-9hms]+$", "", self.title).replace("_", " ")
        self.source = p._files
        self.base = {}
        self.draft = {}
        self.tools = {}
        self.error = "Reading file…"
        self.note = ""
        self.busy = False
        self.version = None
        self.ticket = None
        self.meta = dict(self.source.files.get(filename) or {})

        def complete(path, version, tools, error):
            self.path, self.version, self.tools, self.error = path, version, tools, error
            return False

        def scan():
            try:
                root = Path(self.source.gcodes_path).resolve(strict=True)
                path = (root / filename).resolve(strict=True)
                if root not in path.parents or not path.is_file():
                    raise ValueError()
                version, tools = read_job(path, self.meta)
                GLib.idle_add(complete, path, version, tools, "")
            except Exception:
                GLib.idle_add(complete, None, None, {}, "Check file and reopen")

        threading.Thread(target=scan, daemon=True).start()

    def guard(self, d, expected):
        if self.error:
            return self.error
        if not expected or mapping(d) != expected:
            return "AFC changed · Reopen file"
        info = self.source.files.get(self.filename) or {}
        if any(info.get(k) != self.meta.get(k) for k in ("uuid", "modified", "size")):
            return "File changed · Reopen"
        for t in self.tools:
            n = self.draft[t]
            reason = operations(d, n)[1]
            if reason and reason != "Home XYZ first":
                return lane_label(n) + " empty" if reason == "Lane not ready" else reason
        return ""

    def warning(self, t, d):
        c, m, g = self.tools[t]
        n = self.draft[t]
        lane = channel(d, n)
        w = number(lane.get("weight"))
        mat = lane.get("material") or ""
        if not lane.get("prep") or not lane.get("load"):
            return "empty"
        if m and mat and m.casefold() != mat.casefold():
            return "material differs"
        if w and g and w < g:
            return "low filament"
        if not mat:
            return "check material"
        if not color(lane.get("color")):
            return "color unknown"
        if c and c != color(lane.get("color")):
            return "color differs"
        if not w:
            return "weight unknown"
        return ""

    def rows(self, d, native):
        if not self.base and mapping(d):
            self.base = mapping(d)
            self.draft = dict(self.base)
        rows = []
        if self.draft:
            for t in self.tools:
                options = [
                    Row(lane_label(n), "map_lane", (t, n), "✓" if n == self.draft[t] else "") for n in LANES
                ]
                rows.append(Row(t, "group", options))
        details = readout("", self.filename)
        for r in native:
            if r.kind == "picture" or (
                r.kind == "button"
                and self.dialog.get_response_for_widget(r.target) == Gtk.ResponseType.REJECT
            ):
                details.append(r)
        for key, name in [
            ("layer_height", "Layer (mm)"),
            ("layer_count", "Layers"),
            ("filament_change_count", "Changes"),
            ("estimated_time", "Time (s)"),
        ]:
            if key in self.meta:
                details.append(Row(name, "info", None, str(self.meta[key])))
        rows.append(Row("Details", "group", details))
        rows.append(Row("Print", "start_job", self))
        return rows

    def select(self, t, n, d):
        if not self.base or self.base != mapping(d):
            return False
        x = channel(d, n)
        if not x.get("load") or not x.get("prep"):
            return False
        self.draft = exchange(self.draft, t, n)
        self.note = ""
        return True

    def identity(self, d):
        return (
            tuple(mapping(d).items()),
            sensors(d),
            self.guard(d, self.base),
            tuple(self.draft.items()),
            tuple(self.tools),
        )

    def start(self, win, d):
        if self.busy or not self.tools or self.guard(d, self.base):
            return
        changes = plan(self.base, self.draft)
        snapshot = sensors(d)
        ticket = self.ticket = object()
        self.busy = True
        self.note = "Verifying AFC…"

        def stop(msg):
            if self.ticket == ticket:
                self.ticket = None
                self.busy = False
                self.error = msg
            return False

        def active():
            return (
                self.ticket == ticket
                and win.dialogs
                and win.dialogs[-1] == self.dialog
                and not win.popup_message
                and win._cur_panels
                and win._cur_panels[-1] == "gcodes"
                and shown(self.dialog.get_widget_for_response(Gtk.ResponseType.OK))
            )

        def checked(fresh, expected):
            if not active() or self.guard(fresh, expected) or sensors(fresh) != snapshot:
                return stop("Check AFC · Reopen file")
            if not changes:
                self.ticket = None
                self.dialog.response(Gtk.ResponseType.OK)
                return False
            script, after = changes.pop(0)
            self.note = "Saving AFC map…"

            def ack(reply, *_):
                if self.ticket != ticket:
                    return False
                if not isinstance(reply, dict) or "error" in reply or "result" not in reply:
                    return stop("Check map · Reopen file")
                verify(after)
                return False

            try:
                if not win._ws.api.gcode_script(script, ack):
                    stop("AFC unavailable")
            except Exception:
                stop("Check map · Reopen file")
            return False

        def verify(expected):
            def worker():
                try:
                    fresh = get_data()
                    if stamp(self.path) != self.version:
                        fresh = {}
                except Exception:
                    fresh = {}
                GLib.idle_add(checked, fresh, expected)

            threading.Thread(target=worker, daemon=True).start()

        GLib.timeout_add_seconds(12, stop, "Timeout · Check AFC map")
        verify(self.base)

    def draw(self, d, index):
        tools = list(self.tools) if self.draft else []
        count = len(tools)
        title = "Start job"
        s = back_arrow(index == BACK) + text(34, 25, title, 18, FG, "start", True)
        secs = int(number(self.meta.get("estimated_time")) or 0)
        duration = f"{secs // 3600}h {secs // 60 % 60}m" if secs >= 3600 else f"{secs // 60}m {secs % 60:02}s"
        s += text(307, 25, "Back" if index == BACK else duration, 15, ACC if index == BACK else DIM, "end")
        s += text(12, 48, fit(self.title, 304, 15), 15, FG)
        s += text(13, 70, "File · required", 14, ACC) + text(179, 70, "AFC · remaining", 14, ACC)
        start = max(0, min(index - 1, count - 3))
        height = 35 if count > 2 else 49
        for j, t in enumerate(tools[start : start + 3], start):
            c, mat, g = self.tools[t]
            n = self.draft[t]
            lane = channel(d, n)
            y = 76 + (j - start) * height
            sel = j == index
            ink = BG if sel else FG
            small = BG if sel else DIM
            s += rect(6, y, 308, height - 3, ACC if sel else BOX, 6)
            mid = y + (height - 3) / 2
            s += chip(12, mid - 11, c, ink) + chip(175, mid - 11, lane.get("color"), ink)
            s += icon("right", 148, mid - 10, 19, ink)
            if count <= 2:
                s += text(41, y + 19, t, 16, ink, "start", True) + text(
                    144, y + 19, grams(g), 14, ink, "end", True
                )
                s += text(41, y + 38, fit(mat or "—", 104, 14), 14, small)
                s += text(202, y + 19, lane_label(n), 15, ink, "start", True) + text(
                    307, y + 19, grams(lane.get("weight")), 13, ink, "end"
                )
                s += text(202, y + 38, fit(lane.get("material") or "Empty", 102, 14), 14, small)
            else:
                s += text(40, mid + 5, t, 15, ink, "start", True) + text(
                    144, mid + 5, grams(g), 14, ink, "end"
                )
                s += text(201, mid + 5, lane_label(n), 14, ink, "start", True) + text(
                    308, mid + 5, grams(lane.get("weight")), 13, ink, "end"
                )
        error = self.guard(d, self.base)
        hint = "Press a tool to change lane"
        if 0 <= index < count:
            t = tools[index]
            warning = self.warning(t, d)
            if warning:
                hint = lane_label(self.draft[t]) + " · " + warning
            elif count > 2:
                hint = (
                    t
                    + " · "
                    + self.tools[t][1]
                    + " → "
                    + str(channel(d, self.draft[t]).get("material") or "—")
                )
        if self.draft != self.base:
            hint = "Draft · Not saved yet"
        if index == BACK:
            hint = "Back · Discard draft" if self.draft != self.base else "Back to files"
        if index == count:
            hint = "File details and preview"
        if index == count + 1:
            hint = "Review before printing"
        hint = self.note if self.busy else error or hint
        if not tools:
            s += middle(127, "AFC", 21, DIM)
        s += middle(
            194 if count > 2 else 188, hint, 13 if count > 2 else 14, RED if error and not self.busy else DIM
        )
        for k, label in enumerate(("Details", "Review print")):
            sel = index == count + k
            x = 6 + 156 * k
            s += rect(x, 201, 152, 35, ACC if sel else BOX, 6) + text(
                x + 76, 224, label, 15, BG if sel else FG, "middle", True
            )
        return s

    def choose(self, d, t, index):
        c, mat, g = self.tools[t]
        s = back_arrow(index == BACK) + text(34, 25, t + " · Choose lane", 17, FG, "start", True)
        s += (
            chip(11, 35, c, FG)
            + text(42, 52, fit(mat or "—", 148, 15), 15, FG)
            + text(306, 52, grams(g) + " needed", 14, DIM, "end")
        )
        for i, n in enumerate(LANES):
            x = channel(d, n)
            y = 64 + 35 * i
            sel = index == i
            ok = x.get("prep") and x.get("load")
            ink = BG if sel else FG if ok else DIM
            s += rect(6, y, 308, 32, ACC if sel else BOX, 5) + chip(12, y + 5, x.get("color"), ink)
            s += text(41, y + 22, lane_label(n), 15, ink, "start", True)
            s += text(104, y + 22, fit(x.get("material") or "—", 87, 14) if ok else "Empty", 14, ink)
            s += text(252, y + 22, grams(x.get("weight")) if ok else "—", 14, ink, "end")
            s += text(304, y + 22, next(k for k, v in self.draft.items() if v == n), 15, ink, "end", True)
        hint = "Back · Keep selection"
        if index != BACK:
            n = LANES[index]
            x = channel(d, n)
            other = next(k for k, v in self.draft.items() if v == n)
            if not x.get("load") or not x.get("prep"):
                hint = "Load filament first"
            elif n == self.draft[t]:
                hint = "Current selection"
            else:
                hint = "Swap " + t + " and " + other + " · " + other + " → " + lane_label(self.draft[t])
        return s + middle(227, hint, 14, DIM)

    def confirm(self, d, yes):
        changed = self.base != self.draft
        s = middle(23, "Save AFC map & print?" if changed else "Start print?", 17, ACC)
        s += middle(45, self.title, 14)
        affected = [t for t in TOOLS if t in self.tools or self.draft[t] != self.base[t]]
        for i, t in enumerate(affected):
            n = self.draft[t]
            y = 68 + 21 * i
            s += text(12, y, t + " → " + lane_label(n), 15, FG, "start", True)
            warning = self.warning(t, d) if t in self.tools else "Also remapped"
            s += text(307, y, warning or "Ready", 14, RED if warning else ACC, "end")
        s += middle(156, "Mapping stays saved in AFC" if changed else "Uses current AFC mapping", 14, DIM)
        return s + buttons(("Back", "Save & print" if changed else "Print"), int(yes))
