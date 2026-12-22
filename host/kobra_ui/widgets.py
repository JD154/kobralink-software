"""Map native KlipperScreen callbacks and widgets to encoder actions."""

from gi.repository import Gtk

from .common import Row, label, pretty, siblings


def bind_names():
    # Capture action names, never command parameters or user input in logs.
    if getattr(Gtk.Button, "_kobra_names", False):
        return
    connect = Gtk.Button.connect

    def remember(w, event, cb, *args, **kwargs):
        func = getattr(cb, "__name__", "")
        if event == "clicked" and func not in ("reset_timeout", "close_screensaver", "remove_keyboard"):
            w._kb_action = func
            if func == "<lambda>" and "_handle_extra_action" in cb.__code__.co_names:
                # The temperature keypad wraps PID and MPC in a lambda.
                for cell in cb.__closure__ or ():
                    name = getattr(cell.cell_contents, "__name__", "")
                    if name in ("pid_calibrate", "mpc_calibrate"):
                        w._kb_action = name
            if (
                func
                in (
                    "confirm_print",
                    "confirm_delete_file",
                    "confirm_delete_directory",
                    "reboot_poweroff",
                    "show_rename",
                    "change_dir",
                    "run_gcode_macro",
                    "load_menu",
                    "_on_keypad_clicked",
                    "show_numpad",
                    "set_temperature",
                    "send_remove_mesh",
                    "send_save_mesh",
                    "open_selector",
                    "connect_network",
                    "remove_confirm_dialog",
                    "change_percent_delta",
                )
                and args
            ):
                w._kb_item = str(args[0])
            if func == "save" and args and args[0] in ("Z_OFFSET_APPLY_PROBE", "Z_OFFSET_APPLY_ENDSTOP"):
                w._kb_item = args[0]
        return connect(w, event, cb, *args, **kwargs)

    Gtk.Button.connect = remember
    dialog_connect = Gtk.Dialog.connect

    def response(dialog, event, cb, *args, **kwargs):
        name = getattr(cb, "__name__", "")
        if event == "response" and name != "reset_timeout":
            dialog._kb_response = name
            if name == "_confirm_send_action_response" and args:
                method = args[0]
                if method == "printer.gcode.script" and len(args) > 1 and isinstance(args[1], dict):
                    script = str(args[1].get("script", "")).strip().upper()
                    method = (script.split() or [""])[0]
                    if method == "BED_MESH_PROFILE":
                        method = next(
                            (
                                v
                                for v in ("BED_MESH_PROFILE SAVE", "BED_MESH_PROFILE REMOVE")
                                if script.startswith(v + "=")
                            ),
                            method,
                        )
                dialog._kb_verb = VERBS.get(method, "Confirm")
        return dialog_connect(dialog, event, cb, *args, **kwargs)

    Gtk.Dialog.connect = response
    Gtk.Button._kobra_names = True


ICONS = {
    "settings": "Settings",
    "refresh": "Refresh",
    "increase": "Increase",
    "decrease": "Decrease",
    "backspace": "Delete digit",
    "complete": "Apply",
    "cancel": "Cancel",
    "resume": "Run",
    "fan-on": "Max",
    "fine-tune": "Adjust",
    "load": "Open",
    "bed-level-t-l": "Rear left",
    "bed-level-t-r": "Rear right",
    "bed-level-b-l": "Front left",
    "bed-level-b-r": "Front right",
    "bed-level-l-m": "Left",
    "bed-level-r-m": "Right",
    "bed-level-t-m": "Rear",
    "bed-level-b-m": "Front",
    "bed-level-center": "Center",
    "printer": "Print",
    "close": "Close",
    "home": "Home",
}
NAMES = {
    "back": "Back",
    "home": "Main menu",
    "printer_select": "Printers",
    "shortcut": "Notifications",
    "estop": "Emergency stop",
    "shutdown": "Power",
}
SAFE = (
    "change_distance",
    "change_temp_delta",
    "change_percent_delta",
    "load_menu",
    "change_dir",
    "show_numpad",
    "switch_preheat_adjust",
    "_refresh_files",
    "change_sort",
    "switch_view_mode",
    "toggle_visibility",
    "hide_numpad",
    "show_rename",
    "show_create_profile",
    "show_fullscreen_thumbnail",
    "confirm_print",
    "confirm_delete_file",
    "confirm_delete_directory",
    "_go_to_submenu",
    "open_selector",
    "switch_info",
)


def combo_options(w):
    model = w.get_model()
    if model is None:
        return []
    col = 0 if isinstance(w, Gtk.ComboBoxText) or model.get_n_columns() == 1 else 1
    return [str(row[col] or "—") for row in model]


def widget_row(w, p, field, idx):
    if field == "input_shaper":
        for name, combo in p.freq_xy_combo.items():
            if w == combo:
                return Row("Shaper " + name[-1].upper(), "combo", w, w.get_active_text() or "—")
        if isinstance(w, Gtk.Scale):
            for name, adj in p.freq_xy_adj.items():
                if w.get_adjustment() == adj:
                    return Row("Frequency " + name[-1].upper(), "range", w, f"{w.get_value():g} Hz")
    if field == "zcalibrate" and isinstance(w, Gtk.ComboBox):
        values = combo_options(w)
        return (
            Row("Method", "combo", w, values[w.get_active()] if w.get_active() >= 0 else "Choose")
            if values
            else None
        )
    if isinstance(w, Gtk.ComboBox):
        names = combo_options(w)
        if not names:
            return None
        i = w.get_active()
        return Row(siblings(w) or "Options", "combo", w, names[i] if i >= 0 else "Choose")
    if isinstance(w, Gtk.Switch):
        return Row(siblings(w) or "Switch", "switch", w, "On" if w.get_active() else "Off")
    if isinstance(w, Gtk.Scale):
        return Row(siblings(w) or "Value", "range", w, f"{w.get_value():g}")
    if isinstance(w, Gtk.Entry):
        val = w.get_text() if w.get_visibility() else "••••"
        return Row(siblings(w) or w.get_placeholder_text() or "Text", "entry", w, val or "Edit")
    if isinstance(w, (Gtk.Image, Gtk.DrawingArea, Gtk.TreeView)):
        return Row("Preview" if isinstance(w, Gtk.Image) else "View details", "picture", w)
    if isinstance(w, Gtk.TextView):
        return Row("Messages", "messages", w)
    act = getattr(w, "_kb_action", "")
    arg = getattr(w, "_kb_item", "")
    name = label(w)
    ic = w.get_name()
    if act == "run_gcode_macro":
        return Row(arg or siblings(w), "button", w, "Run")
    if act in (
        "confirm_print",
        "change_dir",
        "confirm_delete_directory",
        "confirm_delete_file",
        "show_rename",
    ):
        file = arg.rsplit("/", 1)[-1] or name
        return Row(
            file,
            "click" if act in SAFE else "button",
            w,
            {"change_dir": "Open", "confirm_print": "Print", "show_rename": "Rename"}.get(act, "Delete"),
        )
    if act == "load_menu":
        name = siblings(w) or name or pretty(arg)
    if act == "show_fullscreen_thumbnail":
        return Row("Preview", "picture", w.get_image())
    if act == "change_percent_delta":
        name = pretty(arg) + " step " + name
    if not name and ic in ("settings", "resume", "load", "complete"):
        name = siblings(w)
    if not name:
        name = (
            ICONS.get(ic, pretty(ic) if not ic.startswith("Gtk") else "")
            or siblings(w)
            or pretty(act)
            or f"Control {idx + 1}"
        )
    if act in ("update_fan_speed", "update_pin_value", "reset_value"):
        name = ("Reset " if act == "reset_value" else ("Off · " if ic == "cancel" else "Max · ")) + (
            siblings(w) or name
        )
    if field == "extrude" and act == "change_extruder":
        name = "Tool · " + name
    if field == "fine_tune" and w == p.labels.get("speedfactor"):
        name = "Reset speed · " + name
    if field == "fine_tune" and w == p.labels.get("extrudefactor"):
        name = "Reset flow · " + name
    if field == "zcalibrate" and act == "change_distance":
        name = "Step " + name + " mm"
    if field == "bed_mesh" and arg and act in ("send_save_mesh", "send_remove_mesh"):
        name = ("Save " if act == "send_save_mesh" else "Delete ") + arg
    if act == "_on_keypad_clicked":
        if arg == "E":
            return Row("Apply value", "button", w)
        return Row("Delete digit" if arg == "B" else arg, "click", w)
    can_open = act in SAFE or act == "menu_item_clicked"
    if field in ("settings", "gcode_macros") and ic == "settings":
        can_open = True
    return Row(
        name,
        "click" if can_open else "button",
        w,
        "On" if isinstance(w, Gtk.ToggleButton) and w.get_active() else "",
    )


VERBS = {
    "server.files.delete_file": "Delete",
    "server.files.delete_directory": "Delete",
    "BED_MESH_PROFILE SAVE": "Overwrite",
    "BED_MESH_PROFILE REMOVE": "Delete",
    "EXCLUDE_OBJECT": "Exclude",
    "ABORT": "Abort",
    "SAVE_CONFIG": "Save",
    "PID_CALIBRATE": "Start PID",
    "MPC_CALIBRATE": "Start MPC",
    "printer.print.cancel": "Stop print",
    "printer.emergency_stop": "E-stop",
    "machine.services.restart": "Restart",
}
