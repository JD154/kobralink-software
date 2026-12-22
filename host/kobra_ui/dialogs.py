"""Native prompts and confirmation screens."""

import base64
import io
import re
from functools import lru_cache

import cairo
from compact_ui import ACC, BG, BOX, DIM, FG, buttons, rect, text
from gi.repository import Gtk

from .common import (
    Row,
    entries,
    fit,
    label,
    list_header,
    middle,
    readout,
    shown,
    walk,
    width,
)
from .status import diagnostic_lines
from .widgets import widget_row


def picture(w):
    size = w.get_allocation()
    scale = min(1.5, 454 / max(1, size.width), 270 / max(1, size.height))
    surface = cairo.ImageSurface(
        cairo.FORMAT_ARGB32, max(1, int(size.width * scale)), max(1, int(size.height * scale))
    )
    cr = cairo.Context(surface)
    cr.scale(scale, scale)
    w.draw(cr)
    stream = io.BytesIO()
    surface.write_to_png(stream)
    encoded = base64.b64encode(stream.getvalue()).decode("ascii")
    return f'<image xmlns:xlink="http://www.w3.org/1999/xlink" x="6" y="34" width="308" height="176" preserveAspectRatio="xMidYMid meet" xlink:href="data:image/png;base64,{encoded}"/>'


def modal_rows(dialog):
    root = dialog.get_content_area()
    rows = []
    action_area = dialog.get_action_area()
    buttons_seen = set()
    for w in action_area.get_children():
        if not isinstance(w, Gtk.Button) or not shown(w):
            continue
        buttons_seen.add(w)
        r = dialog.get_response_for_widget(w)
        cancel = r in (Gtk.ResponseType.CANCEL, Gtk.ResponseType.NO, Gtk.ResponseType.CLOSE)
        row = Row(label(w) or ("Back" if cancel else "Continue"), "dismiss" if cancel else "button", w)
        if cancel:
            rows.insert(0, row)
        else:
            rows.append(row)
    desc = []
    for w in walk(root):
        if w.get_mapped() and isinstance(w, Gtk.Label) and not w.get_ancestor(Gtk.Button):
            desc.extend(readout("", label(w)) if label(w) else [])
    for w in entries(root):
        if w in buttons_seen or w.is_ancestor(action_area):
            continue
        r = widget_row(w, None, "dialog", len(rows))
        if r:
            rows.append(r)
    # Keep the safe exit at the top. Text is navigable even for long prompts.
    k = int(bool(rows and rows[0].kind == "dismiss"))
    return rows[:k] + desc + rows[k:]


# A control may only bypass the local prompt when its handler opens another
# screen or asks for a decision itself. Never infer this from translated text.
OPENERS = {
    "bed_mesh": ("send_remove_mesh", "send_save_mesh"),
    "exclude": ("exclude_object", "exclude_current"),
    "temperature": ("pid_calibrate", "mpc_calibrate"),
    "main_menu": ("pid_calibrate", "mpc_calibrate"),
    "job_status": ("save_offset", "restart", "cancel"),
    "network": ("remove_confirm_dialog",),
    "network_fallback": ("remove_confirm_dialog",),
    "updater": ("show_update_info",),
}


def opens_prompt(w, p, field, win):
    action = getattr(w, "_kb_action", "")
    if action in ("menu_item_clicked", "_confirm_send_action", "confirm_save"):
        return True
    if action in OPENERS.get(field, ()):
        return True
    if action == "reboot_poweroff" and field in ("shutdown", "splash_screen"):
        method = getattr(w, "_kb_item", "")
        return method in ("shutdown", "reboot") and p.power_action_response(method) is None
    if action == "restart" and field == "updater":
        return p._printer.state in ("printing", "paused")
    if action == "emergency_stop":
        return win._config.get_main_config().getboolean("confirm_estop", False)
    return False


RESPONSE_TITLES = {
    "cancel_confirm": "Stop print?",
    "restart_confirm": "Restart print?",
    "save_confirm": "Save Z offset",
    "save": "Save configuration",
    "confirm_removal": "Network",
    "update_confirm": "Update",
    "reset_confirm": "Recover",
    "reboot_poweroff_confirm": "System",
    "_confirm_send_action_response": "Confirm action",
}
R = Gtk.ResponseType


def printer_prompt(win, dialog):
    """Adapt Klipper action:prompt, never interpret a button name as a safe exit."""
    owner = getattr(win, "prompt", None)
    if (
        getattr(owner, "prompt", None) is not dialog
        or getattr(dialog, "_kb_response", "") != "response"
        or not shown(owner.scroll_box)
    ):
        return
    area = dialog.get_action_area()
    close = None
    choices = []
    for item in owner.buttons:
        button = dialog.get_widget_for_response(item["response"])
        if not shown(button):
            return
        if re.fullmatch(r"RESPOND\s+TYPE=command\s+MSG=action:prompt_end", item["gcode"].strip(), re.I):
            close = button
        else:
            choices.append(button)
    inside = []
    for button in entries(dialog.get_content_area()):
        if button.is_ancestor(area):
            continue
        if not isinstance(button, Gtk.Button) or not shown(button):
            return
        action = getattr(button, "_kb_action", "")
        if action == "close":
            if close is None:
                close = button
        elif action == "_send_action" and button.is_ancestor(owner.scroll_box):
            inside.append(button)
        else:
            return
    if close is None:
        return
    rows = [Row("Close", "dismiss", close)]
    for button in inside + choices:
        name = " ".join(label(button).split())
        if not name or name.lower() in ("cancel", "close") or width(name, 15, True) > 290:
            return
        rows.append(Row(name, "native", button))
    if len(rows) < 2:
        return
    title = owner.header.strip() or "Printer prompt"
    message = owner.text.strip()
    if width(title, 19, True) > 229:
        message = title + "\n" + message
        title = "Printer prompt"
    return title, message or "Choose an option", rows


def decision(dialog):
    """Only adapt known KS prompts. Keep every native response and warning."""
    callback = getattr(dialog, "_kb_response", "")
    if callback not in RESPONSE_TITLES:
        return
    area = dialog.get_action_area()
    root = dialog.get_content_area()
    cancel = dialog.get_widget_for_response(R.CANCEL)
    if not shown(cancel):
        return
    actions = [w for w in area.get_children() if isinstance(w, Gtk.Button)]
    if not 2 <= len(actions) <= 4 or not all(shown(w) for w in actions):
        return
    extra = []
    for w in entries(root):
        if w in actions or w.is_ancestor(area):
            continue
        if callback == "save" and getattr(w, "_kb_action", "") == "save":
            name = {
                "Z_OFFSET_APPLY_PROBE": "Save Z · Probe",
                "Z_OFFSET_APPLY_ENDSTOP": "Save Z · Endstop",
            }.get(getattr(w, "_kb_item", ""))
            if name:
                extra.append(Row(name, "native", w))
                continue
        return
    message = "\n".join(
        label(w)
        for w in walk(root)
        if isinstance(w, Gtk.Label) and w.get_mapped() and not w.get_ancestor(Gtk.Button) and label(w)
    )
    if not message:
        return
    title = RESPONSE_TITLES[callback]
    choices = [Row("Back" if callback == "cancel_confirm" else "Cancel", "dismiss", cancel)]
    # In the print dialog keep Stop one detent from Back, even with Exclude.
    order = (
        (R.APPLY, R.OK, R.ACCEPT)
        if callback in ("confirm_removal", "reset_confirm")
        else (R.OK, R.APPLY, R.ACCEPT)
    )
    for response in order:
        w = dialog.get_widget_for_response(response)
        if w is None:
            continue
        name = " ".join(label(w).split())
        if callback == "_confirm_send_action_response":
            name = getattr(dialog, "_kb_verb", "Confirm")
        elif callback == "cancel_confirm":
            name = "Exclude…" if response == R.APPLY else "Stop print"
        elif callback == "restart_confirm":
            name = "Restart"
        elif callback == "reboot_poweroff_confirm":
            title = dialog.get_title() or title
            if name == "Accept":
                name = "Restart" if "reboot" in message.lower() else "Shut down"
        elif callback == "save_confirm":
            message += "\nKlipper will restart."
        elif callback == "save" and extra:
            name = "Config only"
        if not name:
            return
        choices.append(Row(name, "native", w))
    if {r.target for r in choices} != set(actions):
        return
    choices.extend(extra)
    if len(choices) > 4:
        return
    if callback == "_confirm_send_action_response" and choices[1].name != "Confirm":
        title = choices[1].name
    if callback == "cancel_confirm":
        message = "Stopping ends this print.\nYou cannot resume it."
    if callback == "restart_confirm":
        message = "Start this print again from the beginning?"
    if message.startswith("Delete Directory?"):
        message = message.replace("Delete Directory?", "Delete folder and all its files?", 1)
    return title, message, choices


@lru_cache(maxsize=16)
def prompt_lines(message):
    return diagnostic_lines(message)


def draw_decision(title, lines, rows, index, page, pages):
    s = text(12, 26, fit(title, 235, 19, True), 19, FG, "start", True)
    if pages > 1:
        s += text(308, 26, f"{page + 1} / {pages}", 14, DIM, "end")
    y = 83 - (len(lines) - 1) * 10
    for j, line in enumerate(lines):
        s += text(160, y + j * 20, line, 15, FG, "middle")
    selected = rows[index].name
    if index:
        hints = {
            "Exclude…": "Press to choose an object",
            "Next": "Press to read more",
            "Details": "Press to view details",
            "Config only": "Press to save without Z",
            "Save Z · Probe": "Press to save Z to probe",
            "Save Z · Endstop": "Press to save Z to endstop",
            "Host": "Press to confirm · Host",
            "Both": "Press to confirm · Both",
            "Recover Soft": "Press for soft recovery",
            "Recover Hard": "Press for hard recovery",
            "Printer": "Press to confirm · Printer",
            "E-stop": "Press for emergency stop",
            "Start PID": "Press to start PID",
            "Start MPC": "Press to start MPC",
        }
        hint = hints.get(selected, "Press to " + selected.lower())
    elif len(rows) == 2:
        hint = "Turn right to select " + rows[1].name
    else:
        hint = "Turn to choose · Press to select"
    s += middle(151, hint, 14, ACC)
    names = [r.name for r in rows]
    if len(names) == 2:
        return s + buttons(names, index)
    if any(name.startswith("Save Z") for name in names):
        for j, name in enumerate(names):
            x = 8 + 154 * (j % 2)
            y = 163 + 37 * (j // 2)
            s += rect(x, y, 150, 33, ACC if j == index else BOX, 6)
            s += text(x + 75, y + 22, name, 14, BG if j == index else FG, "middle", True)
        return s
    cell = 308 / len(rows)
    for j, name in enumerate(names):
        x = 6 + cell * j
        size = next((z for z in range(15, 10, -1) if width(name, z, True) <= cell - 10), 11)
        s += rect(x + 2, 170, cell - 4, 59, ACC if j == index else BOX, 7)
        s += text(x + cell / 2, 205, name, size, BG if j == index else FG, "middle", True)
    return s


def draw_printer_prompt(title, lines, rows, index, page, pages):
    if rows[-1].kind == "next_page":
        return draw_decision(title, lines, rows, index, page, pages)
    if len(rows) <= 4 and all(width(r.name, 14, True) < 308 / len(rows) - 12 for r in rows):
        button_names = [r.name for r in rows]
        body = middle(25, title, 17)
        for j, line in enumerate(lines):
            body += text(160, 83 - (len(lines) - 1) * 10 + j * 20, line, 15, FG, "middle")
        hint = "Turn to choose · Press to select" if not index else "Press to send · " + rows[index].name
        return body + middle(151, hint, 14, ACC) + buttons(button_names, index)
    # Long options or a large AFC picker. Only real choices get focus.
    body = list_header(title, index, len(rows), False)
    for j, line in enumerate(lines):
        body += text(160, 48 + j * 18, line, 15, FG, "middle")
    y = 39 + 18 * len(lines)
    count = (236 - y) // 32
    first = max(0, min(index - 1, len(rows) - count))
    for j, r in enumerate(rows[first : first + count], first):
        selected = index == j
        body += rect(6, y, 308, 30, ACC if selected else BOX, 5)
        body += text(160, y + 21, fit(r.name, 297, 15, True), 15, BG if selected else FG, "middle", True)
        y += 32
    return body


def action_verb(row):
    if row.kind == "switch":
        return "Turn off" if row.value == "On" else "Turn on"
    if getattr(row.target, "_kb_action", "") == "run_gcode_macro":
        return "Run macro"
    if row.name in ("Home X", "Home Y", "Home Z", "Home XY", "Home All"):
        return row.name
    for prefix, verb in [
        ("Jog ", "Jog"),
        ("Move ", "Move"),
        ("Restart", "Restart"),
        ("Shut down", "Shut down"),
        ("Shutdown", "Shut down"),
        ("Emergency stop", "E-stop"),
        ("Apply", "Apply"),
        ("Reset", "Reset"),
        ("Power on", "Power on"),
        ("Cool down", "Cool down"),
    ]:
        if row.name.startswith(prefix):
            return verb
    return "Confirm"


def draw_motor_prompt(selected, seconds):
    s = text(12, 26, "Move", 16, DIM, "start", True)
    s += text(308, 26, f"Auto-cancel in {seconds} s", 14, DIM, "end")
    s += middle(66, "Disable motors?", 23)
    s += text(160, 95, "The axes will no longer hold position.", 15, FG, "middle")
    s += text(160, 116, "Home again before moving.", 15, FG, "middle")
    s += middle(151, "Press to disable motors" if selected else "Turn right to select Disable", 15, ACC)
    return s + buttons(("Cancel", "Disable"), selected)
