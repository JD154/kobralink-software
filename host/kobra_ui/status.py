"""Printer startup, connection errors and recovery screens."""

import re

from compact_ui import ACC, BG, BOX, DIM, FG, RED, badge, icon, rect, text

from .common import Row, fit, label, shown, width


def splash_info(p, d):
    message = label(p.labels["text"])
    lines = [x.strip() for x in message.splitlines() if x.strip()]
    first = lines[0] if lines else "Connecting to printer"
    state = d.get("webhooks", {}).get("state")
    if "shutdown" in first.lower():
        state = "shutdown"
    elif "disconnected" in first.lower():
        state = "disconnected"
    elif "error" in first.lower():
        state = "error"
    elif state not in ("shutdown", "error", "disconnected"):
        state = "startup"
    title = {
        "shutdown": "Klipper shutdown",
        "error": "Klipper error",
        "disconnected": "Klipper disconnected",
        "startup": "Connecting",
    }[state]
    reason = lines[1] if len(lines) > 1 and state != "startup" else first
    if (
        state == "error"
        and len(lines) > 2
        and lines[1].startswith(("A FIRMWARE_RESTART", "Please recompile"))
    ):
        reason = lines[2]
    # A lost MCU does not prove that power is off.
    m = re.search(r"Lost communication with MCU (.+)", message, re.I)
    if m:
        reason = "Lost connection to MCU " + m[1]
    return title, reason, message, dict(d, webhooks={"state": state})


def splash_rows(p, message):
    rows = []
    for name, caption, kind in (
        ("menu", "Menu", "click"),
        ("retry", "Retry connection", "click"),
        ("power", "Power on printer", "button"),
        ("restart", "Restart Klipper", "button"),
        ("firmware_restart", "Restart firmware", "button"),
        ("restart_system", "Restart system", "button"),
        ("shutdown", "Shut down system", "button"),
    ):
        w = p.labels.get(name)
        if shown(w):
            rows.append(Row(caption, kind, w))
    if message:
        rows.append(Row("View details", "diagnostic", message))
    rows.append(Row("Connection", "connection"))
    return rows


def draw_splash(title, reason, rows, index, d):
    focus = index == len(rows) - 1
    color = DIM if title == "Connecting" else RED
    s = rect(0, 0, 320, 38, "#152130") + text(11, 26, title, 18, color, "start", True) + badge(d, focus)
    s += text(11, 61, fit(reason, 302, 15), 15, FG)
    start = 0 if focus else max(0, min(index - 2, len(rows) - 6))
    for j, r in enumerate(rows[:-1][start : start + 5], start):
        y = 73 + 33 * (j - start)
        sel = index == j
        ink = BG if sel else FG
        s += rect(6, y, 308, 31, ACC if sel else BOX if j % 2 else BG, 5)
        s += text(15, y + 22, r.name, 17, ink, "start", sel) + icon("right", 288, y + 6, 19, ink)
    if len(rows) > 6:
        s += rect(316, 73 + start * 165 / (len(rows) - 1), 3, 825 / (len(rows) - 1), ACC, 1)
    return s


def diagnostic_lines(message):
    lines = []
    for part in message.splitlines():
        line = ""
        for word in part.split():
            if line and width(line + " " + word, 15, False) > 296:
                lines.append(line)
                line = ""
            while width(word, 15, False) > 296:
                chunk = fit(word, 296, 15).rstrip("…") or word[0]
                lines.append(chunk)
                word = word[len(chunk) :]
            line = (line + " " + word).strip()
        if line:
            lines.append(line)
    return lines or ["No details"]
