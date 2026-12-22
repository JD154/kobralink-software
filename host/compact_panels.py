"""Route KlipperScreen panels and encoder events to the compact views."""

import math
import re
import string
import struct
import textwrap
import time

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
    connection,
    get_data,
    rect,
    text,
    turn,
)
from gi.repository import Gdk, Gtk
from kobra_ui import mesh
from kobra_ui.bed_screws import (
    BED_ACTIONS,
    BED_CORNERS,
    bed_plan,
    bed_prompt,
    bed_rows,
    draw_bed,
    draw_screw,
    run_bed_action,
)
from kobra_ui.common import (
    Row,
    draw_list,
    entries,
    fit,
    label,
    middle,
    motion_block,
    pretty,
    readout,
    shown,
    walk,
)
from kobra_ui.dialogs import (
    action_verb,
    decision,
    draw_decision,
    draw_motor_prompt,
    draw_printer_prompt,
    modal_rows,
    opens_prompt,
    picture,
    printer_prompt,
    prompt_lines,
)
from kobra_ui.fans import FanEditor, draw_fans, fan_guard, fan_rows
from kobra_ui.macros import (
    FavoritePicker,
    Macro,
    draw_macro,
    draw_macro_lanes,
    favorites_for,
    field_value,
    macro_choices,
    macro_message,
    macro_pages,
    macro_rows,
)
from kobra_ui.motion import (
    absolute_rows,
    axis_position,
    draw_move_settings,
    draw_steps,
    move_options,
    movement,
    step_rows,
)
from kobra_ui.print_browser import PrintDirectory, PrintPreviews
from kobra_ui.print_history import PrintHub, finished_rows
from kobra_ui.status import diagnostic_lines, draw_splash, splash_info, splash_rows
from kobra_ui.temperature import (
    HeatEditor,
    Preset,
    confirm_preset,
    draw_presets,
    draw_temperature,
    heat_guard,
    heat_limits,
    preset_rows,
    temperature_rows,
)
from kobra_ui.widgets import NAMES, bind_names, combo_options, widget_row
from kobra_ui.z_offset import Offset
from printer_profile import AFC

TITLES = {
    "gcodes": "Print",
    "gcode_macros": "Macros",
    "bed_level": "Bed level",
    "bed_mesh": "Bed mesh",
    "zcalibrate": "Z calibration",
    "fine_tune": "Fine tune",
    "move_advanced": "Advanced move",
    "more": "All panels",
    "": "All controls",
    "menu": "Homing",
    "job_status": "Print status",
    "settings": "Settings",
}


def build_rows(p, field, root, side=None):
    if field == "gcode_macros" and shown(p.labels.get("macros_menu")):
        # Do not traverse and sort hundreds of GTK labels on every frame.
        header = [
            w for w in walk(root) if getattr(w, "_kb_action", "") in ("change_sort", "load_menu") and shown(w)
        ]
        return macro_rows(p, header)
    if field == "fan":
        return fan_rows(p)
    if field == "bed_level":
        return bed_rows(p, side or [])
    if field == "bed_mesh":
        return mesh.rows(p, side or [])
    widgets = entries(root)
    if field == "move" and shown(p.labels.get("move_menu")):
        return movement(p, widgets)
    if field == "move" and shown(p.labels.get("options_menu")):
        return move_options(p)
    rows = []
    skip = set()
    pad = getattr(p, "labels", {}).get("keypad")
    if field == "move_advanced":
        if not shown(pad):
            return absolute_rows(p, widgets)
        axis = p.numpad_target
        raw = pad.entry.get_text().strip()
        valid = re.fullmatch(r"(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)", raw)
        rows = [Row("Edit " + axis + " target", "entry", pad.entry, raw + " mm" if valid else "Enter mm")]
        if valid:
            rows.append(Row("Move " + axis + " to " + raw + " mm", "button", pad.ok_btn, "Absolute move"))
        return rows + [Row("Cancel", "cancelpad")]
    if field == "temperature" and shown(pad):
        target = getattr(p, "active_heater", None) or getattr(p, "numpad_target", "")
        name = {"extruder": "Nozzle", "heater_bed": "Bed"}.get(target, str(target))
        val = pad.entry.get_text() or "—"
        rows = [
            Row(name + " target", "entry", pad.entry, val),
            Row("Apply " + name.lower() + " target", "button", pad.ok_btn, val),
        ]
        for w in entries(pad):
            if isinstance(w, Gtk.Button) and "calibrat" in label(w).lower():
                rows.append(Row(label(w), "button", w, val))
        return rows + [Row("Cancel", "cancelpad")]
    if field == "extrude" and any(shown(p.labels.get("dist" + str(i))) for i in p.distances):
        steps = step_rows(p, field)
        speeds = [
            Row(f"{v} mm/s", "choose", p.labels[f"speed{v}"], "✓" if int(v) == int(p.speed) else "")
            for v in p.speeds
            if shown(p.labels.get(f"speed{v}"))
        ]
        for name, group, value in [
            ("Distance", steps, f"{p.distance} mm"),
            ("Speed", speeds, f"{p.speed} mm/s"),
        ]:
            if group:
                rows.append(Row(name, "group", group, value))
                skip.update(x.target for x in group)
    if field == "fine_tune":
        rows.append(Row("Z offset", "offset"))
        skip.update(w for k, w in p.labels.items() if k.startswith("z"))
    if field == "temperature":
        selection = []
        sensors = []
        for device, x in p.devices.items():
            name = x["name_button"]
            temp = x["temp"]
            skip.update([name, temp])
            if not shown(name):
                continue
            title = {"extruder": "Nozzle", "heater_bed": "Bed"}.get(device, label(name))
            if shown(temp) and p._printer.device_has_target(device):
                rows.append(Row(title, "click", temp, label(temp)))
                selection.append(
                    Row(
                        "Use " + title.lower(),
                        "heater",
                        (name, device),
                        "On" if device in p.active_heaters else "Off",
                    )
                )
            else:
                sensors.append(Row(title, "click", name, label(temp)))
        presets = preset_rows(p) if p.show_preheat else []
        if presets:
            rows.append(Row("Preheat presets", "group", presets))
            skip.update(r.target for r in presets)
        for w in widgets:
            if getattr(w, "_kb_action", "") == "set_temperature" and getattr(w, "_kb_item", "") == "cooldown":
                rows.append(Row("Cooldown", "button", w))
                skip.add(w)
            elif getattr(w, "_kb_action", "") == "switch_preheat_adjust":
                rows.append(Row("Adjust" if p.show_preheat else "Show presets", "click", w))
                skip.add(w)
        rows.extend(selection + sensors)
    if field == "gcodes":
        # Group all GTK controls for the same file, preserving the active sort.
        files = {}
        for w in widgets:
            func = getattr(w, "_kb_action", "")
            if func not in (
                "confirm_print",
                "change_dir",
                "confirm_delete_file",
                "confirm_delete_directory",
                "show_rename",
            ):
                continue
            path = getattr(w, "_kb_item", "")
            if not path:
                continue
            f = path.rsplit("/", 1)[-1]
            files.setdefault(f, {})[func] = w
            skip.add(w)
        for f, actions in files.items():
            if "change_dir" in actions:
                rows.append(Row(f, "click", actions["change_dir"], "Folder"))
            elif "confirm_print" in actions:
                rows.append(Row(f, "click", actions["confirm_print"], "Print"))
            else:
                continue
        manage = []
        for f, actions in files.items():
            group = [
                Row(title, "click", actions[k])
                for k, title in [
                    ("show_rename", "Rename"),
                    ("confirm_delete_file", "Delete file"),
                    ("confirm_delete_directory", "Delete folder"),
                ]
                if k in actions
            ]
            if group:
                manage.append(Row(f, "group", group))
        if manage:
            rows.append(Row("Manage files", "group", manage))
    for i, w in enumerate(widgets):
        if w in skip:
            continue
        r = widget_row(w, p, field, i)
        if r:
            rows.append(r)
    if field == "zcalibrate":
        rows.sort(key=lambda r: r.kind != "combo")
    if (
        field
        in (
            "system",
            "notifications",
            "move_advanced",
            "fine_tune",
            "zcalibrate",
            "console",
            "spoolman",
            "temperature",
            "limits",
            "network",
            "network_fallback",
            "led",
            "input_shaper",
            "updater",
        )
        or not rows
    ):
        ordered = []
        for w in walk(root):
            if not isinstance(w, Gtk.Label) or not w.get_mapped() or w.get_ancestor(Gtk.Button):
                continue
            s = label(w)
            if s:
                pt = w.translate_coordinates(root, 0, 0) or (0, 0)
                ordered.append((pt[1], pt[0], s))
        if ordered:
            data = [Row(x[2], "info") for x in sorted(ordered)]
            if not rows:
                rows = data
            else:
                rows.append(Row("Details", "group", data))
    if field == "temperature":
        return temperature_rows(p, rows, side)
    return rows


class Submenus:
    def __init__(self, view):
        bind_names()
        self.view = view
        self.z = Offset()
        self.previews = PrintPreviews()
        self.library = PrintHub()
        self.print_dir = PrintDirectory()
        self.job = None
        self.zjob = False
        self.context = None
        self.mode = ""
        self.saved = {}
        self.frames = []
        self.i = 0
        self.lastkey = None
        self.edit = None
        self.revision = 0
        self.dialog = None
        self.top = None
        self.motor_feedback = ("", 0)
        self.macro_feedback = (None, 0)
        self.decision_expiry = 0
        self.picture = None
        self.confirm = None

    def leave(self):
        self.library.select("menu")
        self.mode = ""
        self.context = None
        self.zjob = False
        self.z.clear_review()
        self.z.armed = 0
        self.lastkey = None
        self.frames = []
        self.edit = None
        self.dialog = None
        self.confirm = None

    def reset(self):
        self.mode = ""
        self.edit = None
        self.confirm = None
        self.z.clear_review()
        self.z.armed = 0
        self.revision += 1

    def back(self, win, rows):
        if self.zjob:
            self.leave()
        elif self.mode:
            self.reset()
        elif self.frames:
            self.i = self.frames.pop()[1]
        elif self.job and self.dialog == self.job.dialog:
            self.dialog.response(Gtk.ResponseType.CANCEL)
        elif self.dialog:
            cancel = next((r for r in rows if r.kind == "dismiss"), None)
            if cancel:
                cancel.target.clicked()
        elif win.popup_message:
            win.close_popup_message()
        elif win.keyboard:
            win.remove_keyboard()
        elif len(win._cur_panels) > 1:
            p = win.panels[win._cur_panels[-1]]
            if win._cur_panels[-1] == "gcodes" and self.library.back(p):
                return
            if (getattr(p, "active_heater", None) or getattr(p, "numpad_visible", False)) and hasattr(
                p, "hide_numpad"
            ):
                p.hide_numpad()
            else:
                win.base_panel.back()
        else:
            menu = getattr(win.panels[win._cur_panels[-1]], "buttons", {}).get("menu")
            if shown(menu):
                menu.clicked()

    def pick(self, row, win, p):
        w = row.target
        if row.kind in ("print_page", "print_home", "review_file"):
            self.library.pick(row, win, p, self.view.source)
            return
        if row.kind in ("fan_speed", "fan_off", "fan_max"):
            guard = fan_guard(p, self.view.source.read(), row.value)
            if not guard or not shown(w) or row.value in getattr(p, "_kb_fan_pending", {}):
                p._kb_fan_note = ("Waiting for printer", time.monotonic() + 2)
                return
            p._kb_fan_note = ("", 0)
            self.edit = FanEditor(row, guard)
            self.mode = "fan_speed"
            return
        if row.kind == "heat_target":
            d = self.view.source.read()
            if (
                not shown(w)
                or not heat_guard(d, row.value)
                or row.value in getattr(p, "_kb_heat_pending", {})
            ):
                p._kb_heat_note = ("Waiting for printer", time.monotonic() + 2)
                return
            try:
                limits = heat_limits(p, row.value)
            except (KeyError, ValueError, TypeError, OverflowError):
                p._kb_heat_note = ("Check heater limits", time.monotonic() + 3)
                return
            p._kb_heat_note = ("", 0)
            self.edit = HeatEditor(row, d, limits)
            self.mode = "heat_target"
            return
        if row.kind in ("mesh_view", "mesh_preview"):
            self.mode = row.kind
            self.option = 0
            return
        if row.kind == "screw":
            self.mode = "screw"
            self.edit = [r.target for r in bed_rows(p, []) if r.kind == "screw"]
            self.option = self.edit.index(w)
            return
        if row.kind in BED_ACTIONS + mesh.ACTIONS:
            d = self.view.source.read()
            reason = motion_block(d)
            if reason or not shown(w) or getattr(p, "_kb_probing", None):
                win.show_popup_message(reason or "Printer busy")
                return
            self.edit = mesh.plan(p, row, d) if row.kind in mesh.ACTIONS else bed_plan(p, row, d)
            self.mode = "confirm"
            self.confirm = (row.key(), row.name, row.value)
            self.yes = False
            self.expire = time.monotonic() + 12
            return
        if row.kind == "favorites":
            self.edit = FavoritePicker(favorites_for(p), w)
            self.mode = "favorites"
            return
        if row.kind == "macro":
            self.review_macro(row, self.view.source.read())
            return
        if row.kind == "next_page":
            self.dialog._kb_page += 1
            return
        if row.kind == "native":
            dialog = self.dialog
            if not win.dialogs or win.dialogs[-1] is not dialog or not shown(w):
                return
            if w.get_toplevel() != dialog or time.monotonic() >= self.decision_expiry:
                return
            # A Save Z button inside the config dialog isn't an action-area
            # response. KS's save handler expects the parent dialog as sender.
            if dialog._kb_response == "save" and getattr(w, "_kb_action", "") == "save":
                win.save(dialog, w._kb_item)
            else:
                if dialog._kb_response == "response":
                    self.i = 0
                w.clicked()
            return
        if (
            row.kind == "button"
            and not win.dialogs
            and shown(w)
            and opens_prompt(w, p, win._cur_panels[-1], win)
        ):
            w.clicked()
            return
        if row.kind == "motor_prompt":
            if not shown(w) or win.dialogs:
                return
            self.motor_feedback = ("", 0)
            # Keep the original dialog and its response callback. Only its
            # presentation changes, so this adapter never sends a second command.
            w.clicked()
            dialog = getattr(win, "confirm", None)
            if win.dialogs and win.dialogs[-1] is dialog:
                dialog._kobra_motors = (w, time.monotonic() + 12)
            return
        if row.kind == "classic":
            self.view.return_home(win, classic=True)
            return
        if row.kind == "cancelpad":
            p.hide_numpad()
            return
        if row.kind == "group":
            self.frames.append((row.name, self.i))
            self.i = next((i for i, r in enumerate(w) if r.value == "✓"), 0)
            return
        if row.kind == "offset":
            self.z.enter(self.view.source.read())
            self.mode = "offset"
        elif row.kind == "choose":
            if shown(w):
                w.clicked()
            if self.frames:
                self.i = self.frames.pop()[1]
        elif row.kind in ("click", "dismiss"):
            if shown(w):
                w.clicked()
                if AFC and getattr(w, "_kb_action", "") == "confirm_print" and win.dialogs:
                    from kobra_ui.afc_print import JobReview

                    win.dialogs[-1]._kobra_job = JobReview(p, w._kb_item, win.dialogs[-1])
                if (
                    win._cur_panels[-1] == "move_advanced"
                    and getattr(w, "_kb_action", "") == "show_numpad"
                    and getattr(p, "numpad_visible", False)
                ):
                    p.labels["keypad"].entry.set_text("")
        elif row.kind == "heater":
            if shown(w[0]):
                p.select_heater(*w)
        elif row.kind in ("switch", "button", "home_all"):
            if isinstance(row, Preset) and not p.active_heaters:
                win.show_popup_message("Select a heater first")
                return
            self.mode = "confirm"
            self.confirm = (row.key(), row.name, row.value)
            self.yes = False
            self.expire = time.monotonic() + 12
        elif row.kind == "combo":
            self.edit = combo_options(w)
            self.model = w.get_model()
            self.base = w.get_active()
            self.option = max(self.base, 0)
            self.mode = "combo"
        elif row.kind == "range":
            self.mode = "range"
            self.range_back = False
            self.base = self.value = w.get_value()
        elif row.kind == "entry":
            self.mode = "entry"
            self.edit = w.get_text()
            self.numeric = w == getattr(getattr(p, "labels", {}).get("keypad"), "entry", None)
            self.char = 0
            self.charset = 0
        elif row.kind == "picture" and w:
            self.mode = "picture"
            self.picture = picture(w)
        elif row.kind == "info":
            self.mode = "info"
            self.option = 0
        elif row.kind == "messages":
            buf = w.get_buffer()
            self.edit = readout("", buf.get_text(*buf.get_bounds(), False)[-5000:])
            self.option = len(self.edit) - 1
            self.mode = "messages"

    def review_macro(self, row, d):
        self.mode = "macro"
        self.confirm = row.signature(d)
        self.pages = macro_pages(row, d)
        self.page = self.option = 0
        self.expire = time.monotonic() + 12

    def macro_input(self, row, win, d, delta, tap):
        if self.mode == "macro_lane":
            self.lane_choice = turn(self.lane_choice, delta, len(LANES) + 1)
            if tap:
                if self.lane_choice != BACK:
                    entry = row.fields[self.option - 1][1]
                    entry.set_text(LANES[self.lane_choice - 1][4:] if self.lane_choice else "")
                self.review_macro(row, d)
            return
        if self.mode == "macro_fields":
            self.option = turn(self.option, delta, len(row.fields) + 1, False)
            if not tap:
                return
            if not self.option:
                self.review_macro(row, d)
                return
            key, w = row.fields[self.option - 1]
            if row.uses_lanes() and key == "LANE":
                self.mode = "macro_lane"
                lane = "lane" + w.get_text()
                self.lane_choice = LANES.index(lane) + 1 if lane in LANES else 0
                return
            self.mode = "macro_entry"
            self.edit = w.get_text()
            self.numeric = w.get_input_purpose() in (Gtk.InputPurpose.DIGITS, Gtk.InputPurpose.NUMBER) or (
                row.name == "BT_LANE_MOVE" and key == "DISTANCE"
            )
            self.char = self.charset = 0
            return
        names = macro_choices(row, self.page, len(self.pages))
        if delta:
            self.option = turn(self.option, delta, len(names), False)
            self.expire = time.monotonic() + 12
        if not tap:
            return
        choice = names[self.option]
        if choice == "Next":
            self.page += 1
            self.option = 0
        elif choice == "Edit":
            self.mode = "macro_fields"
            self.option = 1
        elif choice == "Run macro":
            ready = (
                self.confirm == row.signature(self.view.source.read())
                and shown(row.target)
                and not win.dialogs
                and not win.popup_message
                and time.monotonic() < self.expire
            )
            self.reset()
            if ready:
                row.target.clicked()
                macro_message(win, row)
                self.macro_feedback = (row.target, time.monotonic() + 2.5)
        else:
            self.reset()

    def chars(self):
        if self.numeric:
            if self.mode == "macro_entry":
                return ["Done", "Delete"] + list("0123456789.-") + ["Clear", "Back"]
            return ["Done", "Delete"] + list("0123456789.") + ["Back"]
        keys = ["Done", "Delete", "Space", "ABC / 123"] + list(
            [string.digits + ".-+", string.ascii_lowercase, string.ascii_uppercase, string.punctuation][
                self.charset
            ]
        )
        return keys + (["Clear", "Back"] if self.mode == "macro_entry" else ["Back"])

    def interact(self, row, win, p, d, delta, tap):
        w = row.target
        home_action = row.kind == "home_all" or (
            row.kind == "button"
            and self.context[0][-2:] == ("move", "menu")
            and row.name in ("Home X", "Home Y", "Home Z", "Home XY", "Home All")
        )
        if self.mode in ("heat_target", "fan_speed"):
            choice = self.edit.input(delta, tap)
            if choice:
                editor = self.edit
                self.reset()
                if choice == "apply":
                    editor.apply(win, p, row, self.view.source)
        elif self.mode in ("mesh_view", "mesh_preview"):
            if delta:
                self.option = (self.option + delta) % len(w.points)
            if tap:
                self.reset()
        elif self.mode == "screw":
            if delta:
                self.option = (self.option + delta) % len(self.edit)
            if tap:
                self.i = 1 + self.option
                self.reset()
        elif self.mode == "favorites":
            if self.edit.input(delta, tap):
                self.reset()
                self.i = 0
        elif self.mode in ("macro", "macro_fields", "macro_lane"):
            self.macro_input(row, win, d, delta, tap)
        elif self.mode == "start_job":
            if delta and abs(delta) % 2:
                self.yes = not self.yes
            if tap:
                ok = self.yes and self.confirm == self.job.identity(d)
                self.reset()
                if ok:
                    self.job.start(win, d)
        elif self.mode == "offset":
            if delta:
                self.z.move(delta)
            elif tap:
                rev = self.revision
                self.z.apply(
                    win,
                    d,
                    lambda: self.mode == "offset" and self.revision == rev and self.context is not None,
                )
        elif self.mode == "confirm":
            if delta:
                self.yes = not self.yes if abs(delta) % 2 else self.yes
            if tap:
                ok = self.yes and self.confirm == (row.key(), row.name, row.value) and shown(w)
                plan = self.edit
                self.reset()
                if ok:
                    if row.kind in mesh.ACTIONS:
                        mesh.execute(win, p, row, plan)
                    elif row.kind in BED_ACTIONS:
                        run_bed_action(win, p, row, plan)
                    elif home_action:
                        # Use the same G28 and busy indicator as KlipperScreen.
                        # Recheck Moonraker after confirmation, not just on entry.
                        try:
                            reason = motion_block(get_data())
                        except Exception:
                            reason = "Printer status unavailable"
                        if reason:
                            win.show_popup_message(reason)
                        elif row.kind == "home_all":
                            win._send_action(w, "printer.gcode.script", {"script": "G28"})
                        else:
                            w.clicked()
                    elif isinstance(row, Preset):
                        w.clicked()
                        if self.frames:
                            self.i = self.frames.pop()[1]
                    elif row.kind == "switch":
                        w.set_active(not w.get_active())
                    else:
                        w.clicked()
        elif self.mode == "combo":
            self.option = turn(self.option, delta, len(self.edit))
            if tap:
                self.reset()
                if self.option != BACK and self.option != self.base:
                    w.set_active(self.option)
        elif self.mode == "range":
            adj = w.get_adjustment()
            if delta:
                lo, hi, step = adj.get_lower(), adj.get_upper(), adj.get_step_increment()
                new = self.value + delta * step
                if self.range_back:
                    new += -step if self.value == lo else step
                self.range_back = new < lo - 1e-8 or new > hi + 1e-8
                self.value = max(lo, min(hi, new))
            if tap:
                if not self.range_back and self.base != self.value:
                    w.set_value(self.value)
                    event = Gdk.Event.new(Gdk.EventType.BUTTON_RELEASE)
                    event.button = 1
                    event.window = w.get_window()
                    w.emit("button-release-event", event)
                self.reset()
        elif self.mode in ("entry", "macro_entry"):
            macro = self.mode == "macro_entry"
            if macro:
                w = row.fields[self.option - 1][1]
            keys = self.chars()
            self.char = (self.char + delta) % len(keys)
            if tap:
                if keys[self.char] in ("Back", "Done"):
                    if self.char == 0:
                        w.set_text(self.edit)
                    if macro:
                        self.review_macro(row, d)
                    else:
                        self.reset()
                elif keys[self.char] == "Clear":
                    self.edit = ""
                elif self.char == 1:
                    self.edit = self.edit[:-1]
                elif self.char == 3 and not self.numeric:
                    self.charset = (self.charset + 1) % 4
                elif not w.get_max_length() or len(self.edit) < w.get_max_length():
                    self.edit += " " if self.char == 2 and not self.numeric else keys[self.char]
        elif self.mode in ("info", "messages"):
            if self.mode == "messages":
                self.option = turn(self.option, delta, len(self.edit))
            else:
                self.option = min(max(0, len(row.name) // 140), max(0, self.option + delta))
            if tap:
                self.reset()
        elif self.mode == "diagnostic":
            if tap:
                self.reset()
            else:
                self.option = max(0, min(self.option + delta, len(self.edit) - 7))
        elif self.mode == "connection":
            if not self.view.display.handle(self.view.link, delta, tap) and tap:
                self.reset()
        elif self.mode == "picture":
            if tap:
                self.reset()
        elif tap and row.kind == "motor_accept":
            dialog = self.dialog
            source, deadline = dialog._kobra_motors
            try:
                reason = motion_block(get_data())
            except Exception:
                reason = "Status unavailable"
            if (
                not win.dialogs
                or win.dialogs[-1] is not dialog
                or win.confirm is not dialog
                or not shown(source)
                or not shown(w)
                or time.monotonic() >= deadline
            ):
                reason = "Cancelled"
            if reason:
                if dialog in win.dialogs:
                    dialog.response(Gtk.ResponseType.CANCEL)
            else:
                dialog.response(Gtk.ResponseType.OK)
            self.motor_feedback = (reason or "Request sent", time.monotonic() + 2.5)
        elif tap and row.kind == "diagnostic":
            self.mode = "diagnostic"
            self.edit = diagnostic_lines(w)
            self.option = 0
        elif tap and row.kind == "connection":
            self.mode = "connection"
        elif tap and row.kind == "map_lane":
            if self.job.select(*w, d):
                self.i = self.frames.pop()[1]
        elif tap and row.kind == "start_job":
            if not self.job.guard(d, self.job.base):
                self.mode = "start_job"
                self.confirm = self.job.identity(d)
                self.yes = False
                self.expire = time.monotonic() + 15
        elif tap:
            if home_action or row.kind == "motor_prompt" or (row.kind == "click" and row.name == "Homing"):
                reason = motion_block(d) if shown(w) else "Printer busy"
                if reason:
                    win.show_popup_message(reason)
                    return
            self.pick(row, win, p)

    def overlay(self, row, d):
        w = row.target
        if self.mode in ("heat_target", "fan_speed"):
            return self.edit.draw(d)
        if self.mode in ("mesh_view", "mesh_preview"):
            return mesh.inspect(w, self.option, self.mode == "mesh_preview")
        if self.mode == "screw":
            return draw_screw(self.edit[self.option])
        if self.mode == "favorites":
            return self.edit.draw()
        if self.mode == "macro":
            return draw_macro(row, self.option, self.page, self.pages)
        if self.mode == "macro_lane":
            return draw_macro_lanes(d, self.lane_choice, row.fields[self.option - 1][1])
        if self.mode == "macro_fields":
            fields = [Row("Review macro", "click")] + [
                Row(k, "entry", entry, field_value(entry)) for k, entry in row.fields
            ]
            return draw_list("Parameters", fields, self.option, fit(row.name, 298, 15), allow_back=False)
        if self.mode == "connection":
            return connection(
                d, self.view.link, job_error=self.context[0] == ("job_status",), display=self.view.display
            )
        if self.mode == "diagnostic":
            end = min(self.option + 7, len(self.edit))
            s = back_arrow(True) + text(35, 25, "Details", 18, FG, "start", True)
            if len(self.edit) > 7:
                s += text(308, 24, f"{end} / {len(self.edit)}", 14, DIM, "end")
            for i, line in enumerate(self.edit[self.option : end]):
                s += text(11, 56 + i * 23, line, 15, FG)
            return s + middle(
                229, "Turn to scroll · Press to return" if len(self.edit) > 7 else "Press to return", 14, DIM
            )
        if self.mode == "start_job":
            return self.job.confirm(d, self.yes)
        if self.mode == "offset":
            return self.z.draw(d)
        if self.mode == "confirm":
            if row.kind in mesh.ACTIONS:
                return mesh.prompt(row, self.edit, self.yes)
            if row.kind in BED_ACTIONS:
                return bed_prompt(row, self.edit, self.yes)
            if isinstance(row, Preset):
                return confirm_preset(row, self.yes)
            if row.kind == "home_all":
                return (
                    middle(38, "Home All", 20, ACC)
                    + middle(88, "Home X, Y and Z?", 21)
                    + middle(130, "Keep the axes clear", 15, DIM)
                    + buttons(("Cancel", "Home All"), int(self.yes))
                )
            if row.kind == "switch" and row.name in ("Invert X", "Invert Y", "Invert Z"):
                return (
                    middle(40, "Axis inversion", 17, ACC)
                    + middle(85, row.name + "?", 21)
                    + middle(132, "On → Off" if row.value == "On" else "Off → On", 17)
                    + buttons(("Cancel", "Apply"), int(self.yes))
                )
            name = row.name
            lines = textwrap.wrap(name, 24) or ["Continue"]
            if len(lines) > 3:
                lines = lines[:2] + [lines[-1]]
            verb = action_verb(row)
            hint = "Press to confirm" if self.yes else "Turn right to select " + verb
            return (
                middle(32, row.value or "Confirm action", 17, ACC)
                + "".join(middle(67 + 24 * j, x, 17) for j, x in enumerate(lines))
                + middle(148, hint, 14, ACC)
                + buttons(("Cancel", verb), int(self.yes))
            )
        if self.mode == "combo":
            return draw_list(
                row.name,
                [Row(v, "info", None, "✓" if i == self.base else "") for i, v in enumerate(self.edit)],
                self.option,
            )
        if self.mode == "range":
            adj = w.get_adjustment()
            f = (self.value - adj.get_lower()) / max(0.000001, adj.get_upper() - adj.get_lower())
            unit = " mm/s" if row.value.endswith(" mm/s") else ""
            return (
                back_arrow(self.range_back)
                + middle(36, row.name, 17)
                + middle(102, "Back" if self.range_back else f"{self.value:g}" + unit, 34, ACC)
                + rect(16, 130, 288, 9, BOX, 4)
                + rect(16, 130, 288 * f, 9, ACC, 4)
                + middle(176, f"Step {adj.get_step_increment():g}   ·   Current {self.base:g}", 15)
                + middle(
                    218, "Press to discard" if self.range_back else "Press to apply · Hold for Home", 14, DIM
                )
            )
        if self.mode in ("entry", "macro_entry"):
            if self.mode == "macro_entry":
                name, w = row.fields[self.option - 1]
                row = Row(name)
            field = self.edit if w.get_visibility() else "•" * len(self.edit)
            keys = self.chars()
            choice = keys[self.char]
            return (
                middle(28, row.name, 17)
                + middle(73, field[-22:] + "_", 18, ACC)
                + rect(80, 102, 160, 60, ACC, 9)
                + middle(141, choice, 21, BG)
                + text(12, 136, fit(keys[self.char - 1], 58, 13), 13, DIM)
                + text(308, 136, fit(keys[(self.char + 1) % len(keys)], 58, 13), 13, DIM, "end")
                + middle(
                    193,
                    "Done · Delete · 0–9 · . · −"
                    if self.mode == "macro_entry" and self.numeric
                    else "Done · Delete · 0–9 · ."
                    if self.numeric
                    else "Done · Delete · Space · ABC / 123",
                    14,
                )
                + middle(219, "Press to pick · Hold for Home", 14, DIM)
            )
        if self.mode == "messages":
            return draw_list("Messages", self.edit, self.option)
        if self.mode == "picture":
            return middle(25, row.name, 16) + self.picture + middle(231, "Press to return", 13, DIM)
        if self.mode == "info":
            lines = textwrap.wrap(row.name[self.option * 140 :][:140], 24)
            return "".join(middle(35 + i * 28, t, 15) for i, t in enumerate(lines[:7])) + middle(
                228, "Press to return", 13, DIM
            )
        return ""

    def process(self, win, ctrl, packet):
        v = self.view
        stack = tuple(win._cur_panels)
        field = stack[-1] if stack else None
        p = win.panels.get(field)
        dialog = win.dialogs[-1] if win.dialogs else None
        motors = getattr(dialog, "_kobra_motors", None)
        self.job = getattr(dialog, "_kobra_job", None)
        prompt = None
        printer_dialog = False
        d = v.source.read()
        finished = stack == ("job_status",) and p and p.state in ("complete", "cancelled") and p.can_close
        library = field == "gcodes" and self.library.page != "all" and not win.keyboard
        splash = stack == ("splash_screen",) and p is not None and not dialog and not win.popup_message
        standalone = (
            self.zjob
            and stack == ("job_status",)
            and not dialog
            and not win.popup_message
            and d.get("print_stats", {}).get("state") in ("printing", "paused")
        )
        if self.zjob and not standalone:
            self.leave()
        if dialog and isinstance(dialog, Gtk.Dialog):
            title = dialog.get_title() or "Confirmation"
            key = (stack, dialog)
            if not motors and not self.job:
                prompt = printer_prompt(win, dialog)
                printer_dialog = bool(prompt)
                if not prompt:
                    prompt = decision(dialog)
            if motors:
                rows = [
                    Row("Cancel", "dismiss", dialog.get_widget_for_response(Gtk.ResponseType.CANCEL)),
                    Row("Disable", "motor_accept", dialog.get_widget_for_response(Gtk.ResponseType.OK)),
                ]
            elif prompt:
                title, message, rows = prompt
                lines = prompt_lines(message)
                pages = (len(lines) + 4) // 5
                if getattr(dialog, "_kb_message", None) != message:
                    dialog._kb_page = 0
                    dialog._kb_message = message
                page = dialog._kb_page
                ps = d.get("print_stats", {})
                status = (d.get("webhooks", {}).get("state"), ps.get("state"), ps.get("filename"))
                key += (message, page, tuple((r.name, r.target) for r in rows), status)
                if pages > 1 and dialog._kb_response == "update_confirm":
                    rows.append(Row("Details", "diagnostic", message))
                    lines = lines[:4] + ["… See Details for the full list"]
                    pages = 1
                elif page + 1 < pages:
                    rows = [rows[0], Row("Next", "next_page")]
                lines = lines[page * 5 : page * 5 + 5]
            else:
                rows = modal_rows(dialog)
            if self.job:
                rows = self.job.rows(d, rows)
                key += (tuple(self.job.tools), bool(self.job.base))
        elif win.popup_message:
            title = "Notice"
            rows = readout("", label(win.popup_message))
            key = (stack, win.popup_message)
        elif splash:
            title, reason, message, d = splash_info(p, d)
            rows = splash_rows(p, message)
            key = (stack, p, title, reason, tuple(r.name for r in rows))
        elif standalone:
            title = "Z offset"
            rows = [Row(title, "offset")]
            key = (stack, "offset", d.get("print_stats", {}).get("state"))
        elif finished or library:
            title = "Print"
            rows = finished_rows(p) if finished else self.library.rows(p)
            key = (stack, p, p.state, p.filename) if finished else (stack, p, self.library.page)
        elif p and (
            len(stack) > 1
            or (field == "job_status" and getattr(p, "state", None) not in ("printing", "paused"))
        ):
            title = TITLES.get(field, getattr(p, "title", "") or pretty(field))
            if stack == ("splash_screen", ""):
                title = "Menu"
            menu = tuple(str(m) for m in (getattr(p, "menu", []) or []))
            if len(menu) > 1:
                title = pretty(str(menu[-1]).removesuffix("_menu"))
            key = (
                stack,
                p,
                menu,
                getattr(p, "cur_directory", None),
                getattr(p, "active_heater", None),
                getattr(p, "numpad_visible", False),
            )
            if field == "move_advanced" and p.numpad_visible:
                key += (p.numpad_target,)
            side = []
            for name, w in win.base_panel.control.items():
                if name in NAMES and shown(w):
                    side.append(
                        Row(
                            NAMES[name],
                            "click" if name in ("back", "home", "shortcut", "printer_select") else "button",
                            w,
                        )
                    )
            if stack[0] in ("main_menu", "job_status"):
                side.append(Row("Classic view", "classic"))
            if field == "gcodes":
                if self.context != key:
                    self.print_dir = PrintDirectory()
                if not self.frames and not win.keyboard:
                    self.print_dir.update(p)
            rows = build_rows(p, field, p.content, side)
            if field == "gcodes" and self.context == key and self.lastkey and not self.frames and self.i > 0:
                # Follow the selected model when a new upload shifts the rows.
                # At the top, leave the first item visible in the chosen sort.
                old = self.lastkey[-1][1]
                if getattr(old, "_kb_action", "") in ("confirm_print", "change_dir") and (
                    self.i >= len(rows) or rows[self.i].target is not old
                ):
                    self.i = next(
                        (
                            i
                            for i, r in enumerate(rows)
                            if getattr(r.target, "_kb_item", None) == old._kb_item
                        ),
                        self.i,
                    )
            if field == "bed_level":
                key += (tuple(r.key() for r in rows), rows[0].value)
            elif field == "bed_mesh":
                key += (mesh.signature(p),)
                if p.show_create:
                    title = "Save profile"
            elif field == "temperature" and rows and rows[0].kind == "heat_target":
                key += (p.show_preheat,)
            elif side:
                rows.append(Row("Shortcuts", "group", side))
            if field == "job_status":
                key += (p.state,)
                # Preserve KlipperScreen's recovery actions and the back arrow.
                if p.state == "error":
                    rows.append(Row("Connection", "connection"))
        else:
            self.leave()
            return None
        if self.context != key:
            self.reset()
            self.frames = []
            self.i = (
                self.saved.get(key, 0)
                if not splash and not dialog and not (field == "move_advanced" and p.numpad_visible)
                else 0
            )
            if (
                field == "bed_mesh"
                and rows
                and rows[0].kind == "mesh_view"
                and not dialog
                and not win.popup_message
            ):
                if self.i == len(rows) - 1:
                    self.i = 0
            if field == "gcode_macros" and rows and rows[0].kind in ("macro", "favorites"):
                self.i = 0
            if finished or library:
                self.i = 0
            self.context = key
            self.dialog = dialog
            self.lastkey = None
            if standalone:
                self.mode = "offset"
                self.z.enter(d)
        if library and not dialog and not win.popup_message and self.library.focus and self.i != BACK:
            self.i = next((i for i, r in enumerate(rows) if r.target == self.library.focus), self.i)
        self.top = title
        if self.mode == "favorites":
            # Pinning moves the editor row down. Keep edits anchored to it.
            self.i = next((i for i, r in enumerate(rows) if r.kind == "favorites"), 0)
            if not rows or rows[self.i].kind != "favorites" or self.edit.store is not favorites_for(p):
                self.reset()
                self.lastkey = None
        if not rows:
            rows = [Row("No items · Hold for Home")]
        for depth, (name, parent) in enumerate(self.frames):
            if (
                parent >= len(rows)
                or rows[parent].name != name
                or rows[parent].kind != "group"
                or not rows[parent].target
            ):
                self.frames = self.frames[:depth]
                self.i = 0
                self.reset()
                break
            title, rows = name, rows[parent].target
        # A modal can only go back via a known safe dismiss action.
        allow_back = (
            not splash
            and not motors
            and not prompt
            and (not dialog or bool(self.job) or bool(self.frames) or any(r.kind == "dismiss" for r in rows))
        )
        if not allow_back and self.i == BACK:
            self.i = 0
        if prompt and not self.mode and self.i and time.monotonic() >= self.decision_expiry:
            self.i = 0
            self.lastkey = None
        self.i = min(self.i, len(rows) - 1)
        row = Row("Back", "back") if self.i == BACK else rows[self.i]
        if self.mode in ("macro", "macro_fields", "macro_entry", "macro_lane"):
            if not isinstance(row, Macro) or self.confirm != row.signature(d):
                self.reset()
                self.lastkey = None
            elif self.mode == "macro" and self.option and time.monotonic() >= self.expire:
                self.option = 0
                self.lastkey = None
        if self.mode == "fan_speed" and (
            row.kind != self.edit.kind
            or row.value != self.edit.device
            or self.edit.guard != fan_guard(p, d, row.value)
            or time.monotonic() >= self.edit.expires
        ):
            self.reset()
            self.lastkey = None
            p._kb_fan_note = ("Edit canceled · Check speed", time.monotonic() + 3)
        if self.mode == "heat_target" and (
            row.kind != "heat_target"
            or row.value != self.edit.device
            or self.edit.guard != heat_guard(d, row.value)
            or time.monotonic() >= self.edit.expires
        ):
            self.reset()
            self.lastkey = None
            p._kb_heat_note = ("Edit canceled · Check target", time.monotonic() + 3)
        if self.mode == "combo" and (
            row.kind != "combo"
            or not shown(row.target)
            or row.target.get_model() != self.model
            or row.target.get_active() != self.base
            or combo_options(row.target) != self.edit
        ):
            self.reset()
        if self.mode == "confirm" and (
            self.confirm != (row.key(), row.name, row.value) or time.monotonic() > self.expire
        ):
            self.reset()
        if self.mode == "start_job" and (
            not self.job or self.confirm != self.job.identity(d) or time.monotonic() > self.expire
        ):
            self.reset()
        jobkey = self.job.identity(d) if self.job else None
        statuskey = (key, tuple(self.frames), self.revision, jobkey, row.key())
        zchanged = self.mode == "offset" and self.z.observe(d)
        pos, short, long, token, errors = struct.unpack(">iBBBB", packet)
        delta = pos - ctrl.pos
        if delta or dialog or win.popup_message:
            self.library.cancel_check()
        taps, backs = (short - ctrl.short) % 256, (long - ctrl.long) % 256
        bad = errors != ctrl.errors or taps + backs > 1
        ctrl.pos, ctrl.short, ctrl.long, ctrl.errors = pos, short, long, errors
        ctrl.context = ctrl.selected = None
        event = "idle"
        if prompt and bad:
            self.reset()
            self.i = 0
            row = rows[0]
        if motors:
            source, deadline = motors
            if (
                time.monotonic() >= deadline
                or win.confirm is not dialog
                or not shown(source)
                or not all(shown(r.target) for r in rows)
                or motion_block(d)
            ):
                dialog.response(Gtk.ResponseType.CANCEL)
                self.motor_feedback = ("Cancelled", time.monotonic() + 2.5)
                ctrl.reset()
                self.lastkey = None
                return b"\0refresh list"
            if bad:
                self.i = 0
                row = rows[0]
        if self.job and self.job.busy:
            ctrl.reset()
        elif bad or self.lastkey != statuskey or zchanged:
            if bad:
                self.z.armed = 0
                if self.z.plan or self.z.home_review:
                    saving = bool(self.z.plan)
                    self.z.clear_review()
                    self.z.saving = saving
                if self.mode in (
                    "confirm",
                    "start_job",
                    "macro",
                    "macro_entry",
                    "macro_fields",
                    "macro_lane",
                    "screw",
                    "heat_target",
                    "fan_speed",
                ):
                    self.reset()
            if self.lastkey and self.lastkey[-1] != row.key() and self.mode and not standalone:
                self.reset()
            ctrl.reset()
            event = "focus"
        elif delta or (token == ctrl.token and (taps or backs)):
            ctrl.reset()
            event = "focus" if delta else "back" if backs else "select"
            if delta and not self.mode:
                self.i = turn(self.i, delta, len(rows), allow_back)
                if prompt:
                    self.decision_expiry = time.monotonic() + 12
                row = Row("Back", "back") if self.i == BACK else rows[self.i]
            elif not delta and (
                backs
                or (
                    taps
                    and ((self.i == BACK and not self.mode) or (self.mode == "offset" and self.z.returning))
                )
            ):
                self.back(win, rows)
                self.lastkey = None
                return b"\0back list"
            elif win.popup_message and not dialog and not delta:
                win.close_popup_message()
                self.leave()
                return b"\0dismiss"
            else:
                before = self.mode
                self.interact(row, win, p, d, delta, not delta and taps)
                if self.mode == "offset" and before != "offset":
                    self.z.observe(d)
                if (
                    not delta
                    and not self.mode
                    and (not before or before in ("confirm", "combo", "entry", "range", "macro", "favorites"))
                ):
                    self.lastkey = None
                    return b"\0refresh list"
        self.lastkey = (key, tuple(self.frames), self.revision, jobkey, row.key())
        if self.i != BACK and not splash and not self.frames and not dialog and not win.popup_message:
            if len(self.saved) > 64:
                self.saved.clear()
            self.saved[key] = self.i
        detail = ""
        if field == "bed_mesh" and not dialog and not win.popup_message and self.frames:
            if row.kind == "mesh_preview":
                detail = "View only · Keeps active mesh"
            elif row.kind == "mesh_clear":
                detail = "Keeps saved profiles"
            elif row.kind == "group" and title == "Profiles":
                detail = "Profiles · Press for options"
        if field == "bed_level" and not dialog and not win.popup_message:
            if title == "Tools" or "screws" not in p.buttons:
                detail = "Manual moves · Press to review"
            elif row.kind == "screw":
                detail = "Press to view adjustment"
        if field == "gcode_macros" and not dialog and not win.popup_message:
            if isinstance(row, Macro):
                button, until = self.macro_feedback
                detail = (
                    "Request sent"
                    if row.target == button and time.monotonic() < until
                    else (
                        "Favorites · Press to review"
                        if not self.frames
                        else "Press to review · Edit parameters"
                        if row.fields
                        else "Press to review"
                    )
                )
            elif row.kind == "favorites":
                detail = "Choose macros to pin at the top"
            elif self.frames:
                detail = "Press to return"
            elif shown(p.labels.get("options_menu")):
                title = "Visible macros"
        if field == "move" and not dialog and not win.popup_message:
            if title == "Jog by step":
                detail = "Relative moves · Current positions"
            if title in ("Jog X", "Jog Y", "Jog Z"):
                detail = "Current " + title[-1] + " · " + axis_position(p.labels["pos_" + title[-1].lower()])
        if field == "move_advanced" and not dialog and not win.popup_message and not self.frames:
            if p.numpad_visible:
                title = "Absolute " + p.numpad_target
                detail = "Current · " + axis_position(p.buttons[p.numpad_target])
            else:
                title = "Go to position"
                detail = "Absolute moves · Current positions"
        if field == "temperature" and not dialog:
            if p.active_heater:
                detail = "Set target · °C"
            else:
                detail = "Selected: " + (
                    ", ".join(
                        x.replace("heater_bed", "bed").replace("extruder", "nozzle") for x in p.active_heaters
                    )
                    or "none"
                )
        if field == "gcodes" and not dialog and not self.frames:
            detail = "Press to return" if self.i == BACK else fit(row.name, 289, 14)
        if field == "zcalibrate" and not dialog:
            detail = label(p.widgets["zposition"])
        if self.mode == "offset":
            v.source.fast_until = time.monotonic() + 1
        if field == "move" and not dialog and not self.frames and row.kind == "motor_prompt":
            message, until = self.motor_feedback
            if time.monotonic() < until:
                row.value = message
        if motors:
            body = draw_motor_prompt(self.i, max(1, math.ceil(deadline - time.monotonic())))
        elif self.mode:
            body = self.overlay(row, d)
        elif printer_dialog:
            body = draw_printer_prompt(title, lines, rows, self.i, page, pages)
        elif prompt:
            body = draw_decision(title, lines, rows, self.i, page, pages)
        elif splash:
            body = draw_splash(title, reason, rows, self.i, d)
        elif self.job and not self.frames:
            body = self.job.draw(d, self.i)
        elif self.job and title in self.job.tools:
            body = self.job.choose(d, title, self.i)
        elif (finished or library) and not dialog and not win.popup_message and not self.frames:
            body = self.library.draw(p, rows, self.i, self.previews, d, finished)
        elif (
            field == "gcodes"
            and not self.frames
            and not dialog
            and not win.popup_message
            and getattr(row.target, "_kb_action", "") == "confirm_print"
        ):
            body = self.previews.draw(p, rows, self.i)
        elif (
            field == "fan"
            and not dialog
            and not win.popup_message
            and not self.frames
            and rows[0].kind == "fan_speed"
        ):
            body = draw_fans(p, rows, self.i)
        elif (
            field == "temperature"
            and not dialog
            and not win.popup_message
            and not self.frames
            and rows[0].kind == "heat_target"
        ):
            body = draw_temperature(p, d, rows, self.i)
        elif (
            field == "bed_mesh"
            and not dialog
            and not win.popup_message
            and not self.frames
            and not p.show_create
        ):
            body = mesh.dashboard(p, rows, self.i)
        elif (
            field == "bed_level"
            and not dialog
            and not win.popup_message
            and not self.frames
            and rows[0].kind == "bed_probe"
            and set(p.screw_positions) == set(BED_CORNERS)
        ):
            body = draw_bed(rows, self.i)
        elif field == "move" and title == "Step presets" and self.frames:
            body = draw_steps(rows, self.i)
        elif (
            field == "move"
            and not dialog
            and not win.popup_message
            and not self.frames
            and shown(p.labels.get("options_menu"))
        ):
            body = draw_move_settings(rows, self.i)
        elif isinstance(rows[0], Preset):
            body = draw_presets(title, rows, self.i)
        else:
            body = draw_list(title, rows, self.i, detail, allow_back)
        v.draw(win, body)
        if v.surface.get_window():
            v.surface.get_window().raise_()
        kind = self.mode or ("splash" if splash else "panel")
        return bytes([ctrl.token]) + f"{event} list {kind} {self.i}".encode()
