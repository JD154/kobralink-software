"""Filename and secondary metric for the printing and paused views."""

import time

from compact_ui import DIM, RED, changes, text
from printer_profile import AFC
from .common import width
from .print_history import elapsed


def job_metric(panel, data):
    stats = data["print_stats"]
    afc = (data.get("AFC") or {}) if AFC else {}
    if afc.get("error_state"):
        return "AFC error", RED
    total = afc.get("number_of_toolchanges")
    if AFC and not total and getattr(panel, "filename", None) == stats.get("filename"):
        total = (getattr(panel, "file_metadata", None) or {}).get("filament_change_count")
    if isinstance(total, int) and total > 0:
        done = afc.get("current_toolchange")
        if isinstance(done, int) and 0 <= done <= total:
            return changes(dict(afc, number_of_toolchanges=total)), DIM
        return f"AFC —/{total}", DIM
    return "Elapsed " + elapsed(stats), DIM


def job_filename(panel, stats):
    path = stats.get("filename") or ""
    name = path.rsplit("/", 1)[-1] or "—"
    # Measure at 10x to reduce per-glyph rounding for long filenames.
    travel = round(width(name, 130, False) / 10) - 212
    if travel <= 0:
        panel._kb_scroll = None
        return text(310, 62, name, 13, DIM, "end")

    now = time.monotonic()
    duration = stats.get("total_duration") or 0
    previous = getattr(panel, "_kb_scroll", None)
    start = now
    if previous:
        old_path, since, last_seen, last_duration = previous
        if old_path == path and now - last_seen < 1.5 and duration >= last_duration:
            start = since
    panel._kb_scroll = (path, start, now, duration)

    # Hold each end for reading. Integer steps avoid redrawing identical frames.
    phase = (now - start) % (1.5 + travel / 24 + 1.75)
    offset = min(travel, max(0, int((phase - 1.5) * 24)))
    title = text(98 - offset, 62, name, 13, DIM)
    return (
        '<defs><clipPath id="filename"><rect x="96" y="46" width="216" height="22"/></clipPath></defs>'
        f'<g clip-path="url(#filename)">{title}</g>'
    )
