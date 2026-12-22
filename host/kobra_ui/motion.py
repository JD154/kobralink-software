"""Movement controls, homing rows, step selection and positioning."""

from compact_ui import ACC, BACK, BG, BOX, DIM, FG, back_arrow, icon, rect, text

from .common import Row, label, list_header, shown


def step_rows(p, field):
    data = []
    for v in p.distances:
        w = p.labels.get(str(v) if field == "move" else f"dist{v}")
        if shown(w):
            data.append(Row(f"{float(v):g} mm", "choose", w, "✓" if float(v) == float(p.distance) else ""))
    return data


def axis_position(w):
    pos = label(w).partition(":")[2].strip()
    return pos + " mm" if pos not in ("", "?") else "Not homed"


def movement(p, widgets):
    rows = [Row("Z offset", "offset")]
    home = p.buttons["home"]
    if home.get_mapped():
        # Keep both rows in place while KlipperScreen marks the button busy.
        rows.append(Row("Home All", "home_all", home, "X · Y · Z" if shown(home) else "Busy"))
        if "delta" not in p._printer.get_config_section("printer")["kinematics"]:
            rows.append(Row("Homing", "click", home))
    step = f"{float(p.distance):g} mm"
    jog = [Row("Step presets", "group", step_rows(p, "move"), step)]
    cfg = p._config.get_config()["main"]
    for axis in "xyz":
        directions = []
        # KlipperScreen reverses the numeric command for inverted X/Y buttons.
        reverse = axis != "z" and cfg.getboolean("invert_" + axis, False)
        for sign in "-+":
            key = ("+" if sign == "-" else "-") if reverse else sign
            w = p.buttons[axis + key]
            if shown(w):
                directions.append(Row(f"Jog {axis.upper()} {sign}{step}", "button", w, "Relative move"))
        if directions:
            jog.append(
                Row("Jog " + axis.upper(), "group", directions, axis_position(p.labels["pos_" + axis]))
            )
    rows.append(Row("Jog by step", "group", jog, step))
    if shown(p.labels["pos_x"]):
        rows.append(Row("Go to position", "click", p.labels["pos_x"], "Absolute"))
    motors = p.buttons.get("motors_off")
    if shown(motors):
        # Only an explicitly bound KlipperScreen confirmation opens directly.
        native = getattr(motors, "_kb_action", "") == "_confirm_send_action"
        rows.append(Row("Disable motors", "motor_prompt" if native else "button", motors))
    tool = p.buttons.get("switch_toolhead")
    if shown(tool):
        rows.append(Row("Switch toolhead", "button", tool))
    for w in widgets:
        if w.get_name() == "settings":
            rows.append(Row("Move settings", "click", w))
    return rows


def move_options(p):
    rows = []
    for axis in ("xy", "z"):
        w = p.options.get("move_speed_" + axis)
        if shown(w):
            rows.append(Row(axis.upper() + " speed", "range", w, f"{w.get_value():g} mm/s"))
    for axis in "xyz":
        w = p.options.get("invert_" + axis)
        if shown(w):
            rows.append(Row("Invert " + axis.upper(), "switch", w, "On" if w.get_active() else "Off"))
    return rows


def draw_move_settings(rows, index):
    body = list_header("Move settings", index, len(rows))
    y = 30
    for i, r in enumerate(rows):
        if r.kind in ("range", "switch") and (i == 0 or rows[i - 1].kind != r.kind):
            body += text(
                14, y + 15, "Jog speed" if r.kind == "range" else "Axis inversion", 14, ACC, "start", True
            )
            y += 21
        ink = BG if i == index else FG
        body += rect(6, y, 308, 25, ACC if i == index else BOX if i % 2 else BG, 5)
        body += text(15, y + 18, r.name, 16, ink, "start", i == index)
        if r.value:
            body += text(304, y + 18, r.value, 15, BG if i == index else DIM, "end")
        else:
            body += icon("right", 288, y + 3, 19, ink)
        y += 27
    return body


def draw_steps(rows, index):
    body = back_arrow(index == BACK) + text(34, 25, "Step presets", 18, FG, "start", True)
    body += text(306, 24, "Back" if index == BACK else "Distance only", 14, ACC, "end", index == BACK)
    start = max(0, min(index - 3, len(rows) - 7))
    for i, r in enumerate(rows[start : start + 7], start):
        y = 39 + 28 * (i - start)
        ink = BG if i == index else FG
        body += rect(6, y, 308, 26, ACC if i == index else BOX if i % 2 else BG, 5)
        body += text(15, y + 19, r.name, 16, ink, "start", i == index)
        if r.value == "✓":
            body += text(304, y + 19, "Active", 14, BG if i == index else ACC, "end", True)
    return body


def absolute_rows(p, widgets):
    rows = [
        Row("Set " + a + " target", "click", p.buttons[a], axis_position(p.buttons[a]))
        for a in p.axes
        if shown(p.buttons.get(a))
    ]
    status = [
        Row("Refresh status", "click", w) for w in widgets if getattr(w, "_kb_action", "") == "query_endstops"
    ]
    for name, w in p.endstop_status.items():
        if shown(w):
            status.append(Row(name.upper(), "info", None, label(w).partition(":")[2].strip()))
    if status:
        rows.append(Row("Endstops", "group", status))
    return rows
