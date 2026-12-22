"""Print entry points and completed jobs. Opening a file only opens its review."""

from datetime import datetime
import math
import re
import time

from gi.repository import GLib
from compact_ui import ACC, BACK, BG, BOX, DIM, FG, RED, back_arrow, icon, rect, text
from printer_profile import AFC
from .common import Row, fit, list_header, shown


def number(value):
    try:
        n = float(value)
        return n if math.isfinite(n) and n > 0 else 0
    except (TypeError, ValueError, OverflowError):
        return 0


def elapsed(job):
    seconds = int(number(job.get("total_duration")) or number(job.get("print_duration")))
    if not seconds:
        return "—"
    hours, rem = divmod(seconds, 3600)
    minutes, seconds = divmod(rem, 60)
    return f"{hours}h {minutes:02}m" if hours else f"{minutes}m {seconds:02}s"


def used(job):
    mm = number(job.get("filament_used"))
    return f"{mm / 1000:.2f} m" if mm >= 1000 else f"{mm:.0f} mm" if mm else "—"


def when(job):
    try:
        stamp = datetime.fromtimestamp(job["end_time"])
        day = "Today" if stamp.date() == datetime.now().date() else stamp.strftime("%d %b")
        return day + stamp.strftime("  %H:%M")
    except (KeyError, ValueError, TypeError, OSError, OverflowError):
        return "—"


def model(path):
    stem = path.rsplit("/", 1)[-1].rsplit(".", 1)[0]
    return (re.split(r"_\d+(?:\.\d+)?mm_", stem, 1, flags=re.I)[0] or stem).replace("_", " ")


def valid_path(path):
    return (
        isinstance(path, str)
        and path.lower().endswith((".gcode", ".gco", ".g"))
        and path.isprintable()
        and "\\" not in path
        and all(part and not part.startswith(".") for part in path.split("/"))
    )


def same_file(expected, current):
    return (
        isinstance(expected, dict)
        and isinstance(current, dict)
        and all(
            expected.get(k) is None or current.get(k) is None or expected[k] == current[k]
            for k in ("size", "modified", "uuid")
        )
    )


def recent_jobs(jobs, files):
    result = {}
    for job in sorted(
        (j for j in jobs if isinstance(j, dict)), key=lambda j: number(j.get("end_time")), reverse=True
    ):
        path = job.get("filename")
        if (
            job.get("status") != "completed"
            or job.get("exists") is False
            or not valid_path(path)
            or path in result
            or path not in files
            or not same_file(job.get("metadata") or {}, files[path])
        ):
            continue
        result[path] = job
        if len(result) == 20:
            break
    return result


def finished_rows(panel):
    path = panel.filename
    rows = [Row("Home", "print_home")]
    if (
        valid_path(path)
        and path in panel._files.files
        and same_file(panel.file_metadata, panel._files.files[path])
    ):
        rows.append(Row("Reprint", "review_file", path))
    rows.append(Row("Recent", "print_page", "recent"))
    extra = [
        Row("Save " + name + " offset", "click", panel.buttons.get("save_offset_" + name))
        for name in ("probe", "endstop")
        if shown(panel.buttons.get("save_offset_" + name))
    ]
    if extra:
        extra.append(Row("Classic view", "classic"))
        rows.append(Row("More", "group", extra))
    return rows


class PrintHub:
    def __init__(self):
        self.select("menu")

    def select(self, page):
        self.page = page
        self.jobs = {}
        self.request = self.pending = None
        self.next_check = 0
        self.message = "Loading history…"
        self.note = ""
        self.until = 0
        self.focus = None

    def cancel_check(self):
        if self.pending is not None:
            self.note = ""
            self.pending = None

    def back(self, panel):
        if self.page == "recent" or (
            self.page == "all" and not panel.showing_rename and panel.cur_directory == "gcodes"
        ):
            self.select("menu")
            return True
        return False

    def update(self, panel):
        now = time.monotonic()
        if now < self.next_check:
            return
        self.next_check = now + 15
        ticket = self.request = object()

        def received(reply, *_):
            if self.request is not ticket:
                return False
            self.request = None
            result = reply.get("result") if isinstance(reply, dict) else None
            jobs = result.get("jobs") if isinstance(result, dict) else None
            self.message = "No completed prints" if isinstance(jobs, list) else "History unavailable"
            self.jobs = recent_jobs(jobs or [], panel._files.files) if isinstance(jobs, list) else {}
            return False

        if not panel._screen._ws.send_method(
            "server.history.list", {"limit": 100, "order": "desc"}, received
        ):
            received(None)

        def timeout():
            return received(None)

        GLib.timeout_add_seconds(6, timeout)

    def rows(self, panel):
        if self.page == "menu":
            return [Row("Recent prints", "print_page", "recent"), Row("All files", "print_page", "all")]
        self.update(panel)
        files = panel._files.files
        return [
            Row(model(path), "review_file", path)
            for path, job in self.jobs.items()
            if path in files and same_file(job.get("metadata") or {}, files[path])
        ] or [Row("All files", "print_page", "all")]

    def pick(self, row, win, panel, source):
        if row.kind == "print_home":
            panel.close_panel()
        elif row.kind == "print_page":
            if win._cur_panels[-1] == "job_status":
                win.show_panel("gcodes", "Print")
            self.select(row.target)
        else:
            self.review(win, panel, source, row.target)

    def review(self, win, panel, source, path):
        if self.pending or not valid_path(path):
            return
        stack = tuple(win._cur_panels)
        finished = stack[-1] == "job_status"
        expected = panel.file_metadata if finished else self.jobs[path].get("metadata")
        expected = dict(expected or panel._files.files.get(path) or {})
        ticket = self.pending = object()
        self.note, self.until = "Checking file…", time.monotonic() + 6

        def checked(reply, *_):
            if ticket is not self.pending:
                return False
            self.pending = None
            if (
                tuple(win._cur_panels) != stack
                or win.dialogs
                or win.popup_message
                or win.panels.get(stack[-1]) is not panel
            ):
                return False
            self.until = time.monotonic() + 3
            data = source.read()
            if (
                data.get("print_stats", {}).get("state") not in ("standby", "complete", "cancelled")
                or data.get("webhooks", {}).get("state") != "ready"
                or data.get("virtual_sdcard", {}).get("is_active")
                or data.get("pause_resume", {}).get("is_paused")
                or (finished and (not panel.can_close or panel.filename != path))
            ):
                self.note = "Printer not ready"
                return False
            fresh = reply.get("result") if isinstance(reply, dict) else None
            if (
                not isinstance(fresh, dict)
                or not fresh.get("size")
                or not same_file(expected, fresh)
                or not same_file(fresh, panel._files.files.get(path))
            ):
                self.note = "File changed or unavailable"
                return False
            self.note = ""
            if finished:
                win.show_panel("gcodes", "Print")
                self.select("recent")
            if win._cur_panels[-1] == "gcodes" and not win.dialogs:
                browser = win.panels["gcodes"]
                browser.confirm_print(None, path)
                if AFC and win.dialogs:
                    from .afc_print import JobReview

                    win.dialogs[-1]._kobra_job = JobReview(browser, path, win.dialogs[-1])
            return False

        if not win._ws.send_method("server.files.metadata", {"filename": path}, checked):
            checked(None)
        GLib.timeout_add_seconds(6, checked, None)

    def draw(self, panel, rows, index, previews, data, finished):
        note = self.note if time.monotonic() < self.until else ""
        if finished:
            return draw_finished(panel, rows, index, previews, data, note)
        if self.page == "menu":
            body = list_header("Print", index, 2)
            for i, row in enumerate(rows):
                y = 45 + 94 * i
                col = BG if index == i else FG
                body += rect(7, y, 306, 83, ACC if index == i else BOX, 9)
                if not i:
                    body += f'<circle cx="36" cy="{y + 40}" r="14" fill="none" stroke="{col}" stroke-width="2.5"/>'
                body += icon("waiting" if not i else "Print", 19, y + 23, 34, col)
                body += text(65, y + 35, row.name, 20, col, "start", True)
                body += text(
                    65,
                    y + 59,
                    "Last completed first" if not i else "Browse files and folders",
                    14,
                    BG if index == i else DIM,
                )
                body += icon("right", 281, y + 30, 21, col)
            return body
        if rows[0].kind != "review_file":
            return (
                list_header("Recent prints", index, 1)
                + f'<circle cx="160" cy="75" r="18" fill="none" stroke="{DIM}" stroke-width="3"/>'
                + icon("waiting", 140, 55, 40, DIM)
                + text(160, 125, self.message, 17, FG, "middle", True)
                + rect(37, 163, 246, 48, ACC if index == 0 else BOX, 8)
                + text(160, 194, "All files", 18, BG if index == 0 else FG, "middle", True)
            )
        focus = max(index, 0)
        path = rows[focus].target
        self.focus = path if index != BACK else None
        job = self.jobs[path]
        body = list_header("Recent prints", index, len(rows))
        body += thumbnail(previews, panel, path, 7, 38, 91)
        body += text(109, 58, when(job), 16, ACC, "start", True)
        body += text(109, 83, elapsed(job) + "   ·   " + used(job), 15)
        folder = path.rpartition("/")[0] or previews.material(panel._files.files[path]) or "G-codes"
        body += text(109, 108, fit(folder, 204, 14), 14, DIM)
        body += text(
            160, 149, fit(note or path.rsplit("/", 1)[-1], 307, 13), 13, ACC if note else DIM, "middle"
        )
        start = max(0, min(focus - 1, len(rows) - 3))
        for i, row in enumerate(rows[start : start + 3], start):
            y = 156 + (i - start) * 28
            if index == i:
                body += rect(6, y, 308, 26, ACC, 5) + icon("right", 287, y + 3, 19, BG)
            body += text(
                13,
                y + 19,
                fit(row.name, 270, 16, i == index),
                16,
                BG if index == i else FG,
                "start",
                i == index,
            )
        return body


def thumbnail(previews, panel, path, x, y, size):
    meta = panel._files.files.get(path) or {}
    image = previews.image(panel, path, meta) if meta else ""
    body = rect(x, y, size, size, "#74869a" if image else BOX, 7)
    if image:
        return body + (
            f'<image xmlns:xlink="http://www.w3.org/1999/xlink" x="{x + 2}" y="{y + 2}" '
            f'width="{size - 4}" height="{size - 4}" xlink:href="data:image/png;base64,{image}"/>'
        )
    return body + icon("Print", x + size / 2 - 18, y + size / 2 - 18, 36, DIM)


def draw_finished(panel, rows, index, previews, data, note):
    complete = panel.state == "complete"
    color = ACC if complete else RED
    path = panel.filename or ""
    stats = data.get("print_stats", {})
    if stats.get("filename") != path or stats.get("state") != panel.state:
        stats = {}
    body = back_arrow(index == BACK)
    body += text(37, 25, "Print complete" if complete else "Print cancelled", 19, color, "start", True)
    body += icon("ready" if complete else "Stop", 281, 4, 27, color)
    body += text(9, 54, fit(model(path) or "Unknown file", 306, 17, True), 17, FG, "start", True)
    body += thumbnail(previews, panel, path, 8, 65, 97)
    bed = data.get("heater_bed", {}).get("temperature")
    for i, (name, value) in enumerate(
        (
            ("Elapsed", elapsed(stats)),
            ("Filament", used(stats)),
            ("Bed now", f"{bed:.0f} °C" if isinstance(bed, (int, float)) else "—"),
        )
    ):
        y = 86 + 32 * i
        body += text(117, y, name, 15, DIM) + text(310, y, value, 16, FG, "end", True)
    hints = {
        "Home": "Return to the main menu",
        "Reprint": "Clear bed · Review before printing",
        "Recent": "Browse completed prints",
        "More": "Other job actions",
    }
    hint = "Return to the main menu" if index == BACK else hints[rows[index].name]
    body += text(160, 184, note or hint, 14, ACC if note else DIM, "middle")
    step = 312 / len(rows)
    for i, row in enumerate(rows):
        body += rect(6 + i * step, 194, step - 4, 40, ACC if index == i else BOX, 6)
        body += text(4 + (i + 0.5) * step, 219, row.name, 15, BG if index == i else FG, "middle", True)
    return body
