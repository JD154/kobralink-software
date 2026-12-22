"""Macro discovery, favorites, parameters and confirmations."""

import json
import os
import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from tempfile import NamedTemporaryFile

from compact_ui import (
    ACC,
    BACK,
    BG,
    BOX,
    DIM,
    FG,
    LANES,
    back_arrow,
    buttons,
    channel,
    lane_color,
    lane_id,
    lane_state,
    rect,
    signature,
    swatch,
    text,
    turn,
)
from gi.repository import Gtk
from printer_profile import AFC

from .common import Row, draw_list, label, middle, shown, walk
from .status import diagnostic_lines

# Keep the native button and entries. The printer owns defaults and validation.
MACRO_SECTIONS = {
    "AFC": ("afc_", "bt_", "htlf_"),
    "Filament & nozzle": (
        "filament_",
        "manual_filament_",
        "unload_",
        "load_filament",
        "runnout_",
        "nozzle_",
        "line_purge",
        "draw_",
        "set_draw_",
        "m600",
        "m701",
        "m702",
    ),
    "Bed & Z offset": ("bed_mesh", "adjust_surface", "set_surface", "make_surface", "load_surface", "m420"),
    "Move & motion": ("lazy_home", "park", "smart_park", "test_speed", "g27", "m201", "m203", "m205", "m900"),
    "Heat & fans": ("set_heater", "temperature_wait", "reset_heater", "set_fan", "reset_fan", "m191", "m141"),
    "Layers": ("set_pause_", "before_layer", "after_layer", "init_layer_gcode", "cancel_all_layer_gcode"),
    "Print": (
        "print_",
        "end_print",
        "start_print",
        "gcode_on_print",
        "pause",
        "resume",
        "cancel_print",
        "clear_pause",
        "m24",
        "m25",
        "m601",
        "m602",
    ),
    "Lights & sound": ("wled", "leds_", "m300"),
    "Timelapse": ("timelapse_", "get_timelapse", "hyperlapse", "test_stream"),
    "Other": (),
}


@lru_cache(maxsize=512)
def macro_section(name):
    key = name.lower()
    if key.endswith("_at_layer"):
        return "Layers"
    return next(
        (section for section, prefixes in MACRO_SECTIONS.items() if key.startswith(prefixes)), "Other"
    )


@dataclass
class Macro(Row):
    fields: tuple = ()
    favorite: bool = False

    def uses_lanes(self):
        return AFC and self.name.upper() in ("BT_CHANGE_TOOL", "BT_LANE_EJECT", "BT_LANE_MOVE")

    def signature(self, d):
        ps = d.get("print_stats", {})
        return (
            self.name,
            self.target,
            tuple((k, w, w.get_text()) for k, w in self.fields),
            signature(d) if self.name.upper().startswith(("BT_", "AFC_", "HTLF_")) else None,
            ps.get("filename"),
            ps.get("state"),
            d.get("webhooks", {}).get("state"),
        )


FAVORITES_FILE = Path(__file__).resolve().parents[1] / "macro-favorites.json"


class MacroFavorites:
    """Store names only. Resolve buttons from the current visible GTK panel."""

    def __init__(self, printer):
        self.printer = printer
        try:
            self.names = self.read().get(printer, [])
        except (OSError, ValueError):
            self.names = []

    def read(self):
        try:
            data = json.loads(FAVORITES_FILE.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return {}
        if not isinstance(data, dict) or any(
            not isinstance(items, list)
            or not all(isinstance(name, str) for name in items)
            or len(set(items)) != len(items)
            for items in data.values()
        ):
            raise ValueError("Invalid favorites")
        return data

    def toggle(self, name):
        data = self.read()
        updated = [n for n in self.names if n != name] if name in self.names else self.names + [name]
        data[self.printer] = updated
        tmp = None
        try:
            with NamedTemporaryFile("w", dir=FAVORITES_FILE.parent, encoding="utf-8", delete=False) as f:
                tmp = Path(f.name)
                json.dump(data, f)
                f.flush()
                os.fsync(f.fileno())
            tmp.replace(FAVORITES_FILE)
        finally:
            if tmp:
                tmp.unlink(missing_ok=True)
        self.names = updated


def favorites_for(p):
    printer = p._screen.state.printer_name or "default"
    store = getattr(p, "_kobra_favorites", None)
    if store is None or store.printer != printer:
        store = p._kobra_favorites = MacroFavorites(printer)
    return store


class FavoritePicker:
    """This editor never holds or clicks a macro button."""

    def __init__(self, store, groups):
        self.store = store
        self.groups = [(group.name, [r.name for r in group.target]) for group in groups]
        self.visible = set(self.groups[-1][1])  # All macros
        self.group = None
        self.i = 0
        self.error = False
        self.refresh_pins()

    def refresh_pins(self):
        # Never move a row under the knob while removing several favorites.
        if self.groups[0][0] == "Pinned macros":
            self.groups.pop(0)
        pins = [name for name in self.store.names if name in self.visible]
        if pins:
            self.groups.insert(0, ("Pinned macros", pins))

    def input(self, delta, tap):
        if self.group is None:
            self.i = turn(self.i, delta, len(self.groups) + 1)
            if tap:
                if self.i in (BACK, len(self.groups)):
                    return True
                self.group, self.i = self.i, 0
        else:
            names = self.groups[self.group][1]
            self.i = turn(self.i, delta, len(names) + 1)
            if delta:
                self.error = False
            if tap:
                if self.i == len(names):
                    return True
                if self.i == BACK:
                    title = self.groups[self.group][0]
                    self.refresh_pins()
                    self.i = next((j for j, (name, _) in enumerate(self.groups) if name == title), 0)
                    self.group = None
                    self.error = False
                else:
                    try:
                        self.store.toggle(names[self.i])
                        self.error = False
                    except (OSError, ValueError):
                        self.error = True
        return False

    def draw(self):
        selected = set(self.store.names)
        if self.group is None:
            title = "Edit favorites"
            rows = [
                Row(name, "group", None, f"{len(selected.intersection(items))} / {len(items)}")
                for name, items in self.groups
            ]
            hint = "Changes save automatically"
        else:
            title, names = self.groups[self.group]
            rows = [Row(name, "favorite", None, "★" if name in selected else "☆") for name in names]
            hint = (
                "Press to remove from favorites"
                if 0 <= self.i < len(names) and names[self.i] in selected
                else "Press to add to favorites"
            )
        rows.append(Row("Done", "done"))
        if self.i == BACK:
            hint = "Press to return"
        if self.i == len(rows) - 1:
            hint = "Return to Macros"
        if self.error:
            hint = "Save failed · Press to retry"
        return draw_list(title, rows, self.i, hint)


def macro_rows(p, widgets):
    store = favorites_for(p)
    selected = set(store.names)
    groups = {k: [] for k in MACRO_SECTIONS}
    rows = []
    for name, m in sorted(p.macros.items(), reverse=p.sort_reverse, key=lambda pair: pair[0].casefold()):
        if not shown(m["row"]):
            continue
        btn = next(
            (
                w
                for w in walk(m["row"])
                if getattr(w, "_kb_action", "") == "run_gcode_macro"
                and getattr(w, "_kb_item", None) == name
                and shown(w)
            ),
            None,
        )
        if btn is None:
            continue
        # KS also matches Jinja calls to params.__setitem__ and __delitem__.
        fields = tuple(
            (k, w) for k, w in m["params"].items() if k not in ("__setitem__", "__delitem__") or w.get_text()
        )
        r = Macro(
            name, "macro", btn, "Review" if fields or name in selected else "Run", fields, name in selected
        )
        rows.append(r)
        groups[macro_section(name)].append(r)
    result = [Row(k, "group", items, str(len(items))) for k, items in groups.items() if items]
    if rows:
        result.append(Row("All macros", "group", rows, str(len(rows))))
    if rows:
        by_name = {r.name: r for r in rows}
        pins = [by_name[name] for name in store.names if name in by_name]
        result = pins + [Row("Edit favorites", "favorites", result, str(len(pins)) if pins else "+")] + result
    for w in widgets:
        act = getattr(w, "_kb_action", "")
        if act == "change_sort":
            result.append(Row("Sort by name", "click", w, "Z to A" if p.sort_reverse else "A to Z"))
        if act == "load_menu":
            result.append(Row("Visible macros", "click", w))
    return result


def field_value(w):
    if w.get_text():
        return w.get_text()
    value = (w.get_placeholder_text() or "").strip()
    # Placeholders can contain Jinja expressions, examples or documentation.
    if re.fullmatch(r"""(['"])[\w.+-]+\1""", value):
        return value[1:-1] + " (default)"
    if re.fullmatch(r"[+-]?\d+(?:\.\d+)?", value):
        return value + " (default)"
    return "Not set"


def macro_pages(row, d):
    lines = diagnostic_lines(row.name)
    for key, w in row.fields:
        value = field_value(w)
        if key == "LANE" and row.uses_lanes():
            lane = "lane" + (w.get_text() or w.get_placeholder_text() or "")
            if lane in LANES:
                lines.append(lane_id(d, lane) + (" (default)" if not w.get_text() else ""))
                continue
        lines.extend(diagnostic_lines(key + "  ·  " + value))
    if not row.fields:
        lines.append("No parameters set")
    return [lines[i : i + 5] for i in range(0, len(lines), 5)]


def draw_macro_lanes(d, index, entry):
    default = entry.get_placeholder_text() or ""
    s = back_arrow(index == BACK) + middle(25, "Select physical lane", 16)
    for j, lane in enumerate(("", *LANES)):
        x = channel(d, lane)
        y = 40 + 38 * j
        ink = BG if index == j else FG
        s += rect(6, y, 308, 35, ACC if index == j else BOX, 6)
        if not lane:
            s += text(16, y + 23, "Use default · Lane " + default, 16, ink)
            continue
        s += swatch(15, y + 8, 19, 19, lane_color(x))
        s += text(43, y + 23, lane_id(d, lane), 16, ink, "start", True)
        s += text(303, y + 23, lane_state(x), 14, ink, "end")
    return s


def macro_choices(row, page, pages):
    return ["Cancel", "Next" if page + 1 < pages else "Run macro"] + (["Edit"] if row.fields else [])


def draw_macro(row, choice, page, pages):
    names = macro_choices(row, page, len(pages))
    lines = pages[page]
    s = text(12, 24, "Review macro", 17, FG, "start", True)
    if len(pages) > 1:
        s += text(308, 24, f"{page + 1} / {len(pages)}", 14, DIM, "end")
    y = 83 - 10 * (len(lines) - 1)
    for i, line in enumerate(lines):
        s += text(160, y + i * 20, line, 15, ACC if not i and not page else FG, "middle")
    hint = {
        "Cancel": "Turn right to select " + names[1],
        "Next": "Press to read more",
        "Run macro": "Press to run macro",
        "Edit": "Press to edit parameters",
    }[names[choice]]
    return s + middle(151, hint, 14, ACC) + buttons(names, choice)


def macro_message(win, row):
    # Dismiss only KS's synchronous level-1 command echo. Keep all actual
    # printer responses, warnings, errors and follow-up prompts intact.
    popup = win.popup_message
    if not popup:
        return
    button = popup.get_child()
    if not isinstance(button, Gtk.Button) or not button.get_style_context().has_class("message_popup_echo"):
        return
    if label(button).split(maxsplit=1)[:1] == [row.name]:
        win.close_popup_message()
