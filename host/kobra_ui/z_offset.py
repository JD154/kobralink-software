"""Live Z adjustment, homing and reviewed calibration saves."""

import math
import re
import threading
import time
from dataclasses import dataclass

from compact_ui import (
    ACC,
    BG,
    BOX,
    DIM,
    FG,
    RED,
    back_arrow,
    buttons,
    get_data,
    icon,
    rect,
    text,
)
from gi.repository import GLib
from printer_profile import AFC

from .common import fit, middle, motion_block

STEPS = (-50, -25, -10, -5, 5, 10, 25, 50)


def step_format(n):
    return f"{n / 1000:+.3f}".rstrip("0")


def zcontext(d):
    a = d.get("AFC", {})
    ps = d.get("print_stats", {})
    variables = d.get("save_variables", {}).get("variables", {})
    surfaces = variables.get("bed_surfaces") or {}
    surface = surfaces.get("active")
    ephemeral = d.get("gcode_macro _km_save_state", {}).get("is_ephemeral")
    saved = surfaces.get("available", {}).get(surface, {}).get("offset")
    try:
        z = round(float(d["gcode_move"]["homing_origin"][2]), 6)
        if not math.isfinite(z):
            raise ValueError
    except (KeyError, TypeError, IndexError, ValueError):
        z = None
    error = ""
    if z is None or d.get("webhooks", {}).get("state") != "ready":
        error = "Waiting for Klipper"
    elif set(d.get("toolhead", {}).get("homed_axes", "")) != set("xyz"):
        error = "Home XYZ first"
    elif d.get("manual_probe", {}).get("is_active") is not False:
        error = "Finish probing first"
    elif (AFC or a) and (a.get("current_state") != "Idle" or a.get("error_state")):
        error = "Check AFC first"
    elif ps.get("state") not in ("printing", "paused", "standby", "complete", "cancelled"):
        error = "Printer not ready"
    elif not surfaces and ephemeral is None and not AFC:
        pass
    elif ephemeral is None or not surfaces:
        error = "Check surface profile"
    elif surface and not ephemeral and (saved is None or abs(float(saved) - z) > 0.00001):
        error = "Surface offset differs"
    return z, surface, ephemeral, ps.get("state"), ps.get("filename"), error


@dataclass(frozen=True)
class ZSave:
    """One reviewed calibration change. Never add a saved sheet correction twice."""

    command: str
    section: str
    option: str
    before: float
    after: float
    offset: float
    surface: str
    reference: float
    job: tuple

    @classmethod
    def read(cls, d, staged=False):
        z, surface, eph, state, filename, _ = zcontext(d)
        if state in ("printing", "paused") or d.get("pause_resume", {}).get("is_paused"):
            raise ValueError("Wait until the print ends")
        if (
            z is None
            or d.get("webhooks", {}).get("state") != "ready"
            or state not in ("standby", "complete", "cancelled")
            or d.get("idle_timeout", {}).get("state") not in ("Ready", "Idle")
            or d.get("virtual_sdcard", {}).get("is_active") is not False
            or d.get("pause_resume", {}).get("is_paused") is not False
            or d.get("manual_probe", {}).get("is_active") is not False
            or eph
        ):
            raise ValueError("Wait until printer is idle")
        afc = d.get("AFC", {})
        if (AFC or afc) and (afc.get("current_state") != "Idle" or afc.get("error_state")):
            raise ValueError("Check AFC first")
        if not z:
            raise ValueError("No Z offset to save")
        if any(d.get(k, {}).get("target") != 0 for k in ("extruder", "heater_bed")):
            raise ValueError("Turn off heaters first")
        cfg = d["configfile"]
        settings = {k.lower(): v for k, v in cfg["settings"].items()}
        commands = d["gcode"]["commands"]
        axis = settings["stepper_z"]
        if axis["endstop_pin"] == "probe:z_virtual_endstop":
            section = next((k for k in ("probe", "bltouch") if k in settings), None)
            if not section:
                raise ValueError("Check probe in Mainsail")
            option = "z_offset"
            command = "Z_OFFSET_APPLY_PROBE"
        else:
            section, option, command = "stepper_z", "position_endstop", "Z_OFFSET_APPLY_ENDSTOP"
        if any(k not in commands or "gcode_macro " + k.lower() in settings for k in (command, "SAVE_CONFIG")):
            raise ValueError("Check Z commands in Mainsail")
        before = float(settings[section][option])
        after = float(f"{before - z:.3f}")
        if (
            not math.isfinite(after)
            or abs(before - after - z) > 1e-6
            or (section == "stepper_z" and not axis.get("position_min", 0) <= after <= axis["position_max"])
            or (section != "stepper_z" and after < 0)
        ):
            raise ValueError("Check Z calibration")
        surfaces = d.get("save_variables", {}).get("variables", {}).get("bed_surfaces")
        reference = None
        if surfaces or eph is not None or "gcode_macro set_gcode_offset" in settings or AFC:
            # Only migrate the known single-sheet klipper-macros schema.
            # Reject extra fields rather than dropping other calibration data.
            if (
                not surface
                or not re.fullmatch(r"[a-zA-Z0-9_.-]+", surface)
                or eph != 0
                or section == "stepper_z"
                or "SAVE_VARIABLE" not in commands
                or "gcode_macro save_variable" in settings
                or "gcode_macro _init_surfaces" not in settings
                or settings.get("gcode_macro set_gcode_offset", {}).get("rename_existing", "").upper()
                != "_KM_SET_GCODE_OFFSET_BASE"
                or set(surfaces) != {"active", "available", "probe_z", "endstop_z"}
                or surfaces["endstop_z"] != 0
                or surfaces["available"] != {surface: {"offset": z}}
            ):
                raise ValueError("Review bed surfaces first")
            reference = float(surfaces["probe_z"])
            if not math.isfinite(reference):
                raise ValueError("Check surface reference")
        expected = {section: {option: f"{after:.3f}"}} if staged else {}
        if cfg["save_config_pending"] is not staged or cfg["save_config_pending_items"] != expected:
            raise ValueError("Review pending config first")
        return cls(command, section, option, before, after, z, surface, reference, (state, filename))

    def script(self):
        if not self.surface:
            return "SAVE_CONFIG"
        # No SET_SURFACE_OFFSET here. That macro can move a homed toolhead.
        sheet = {
            "active": self.surface,
            "available": {self.surface: {"offset": 0.0}},
            "endstop_z": 0.0,
            "probe_z": self.after,
        }
        return f'SAVE_VARIABLE VARIABLE=bed_surfaces VALUE="{sheet}"\nSAVE_CONFIG'

    def draw(self, yes):
        label = "Endstop" if self.section == "stepper_z" else "Probe"
        s = middle(23, "Save Z offset?", 19)
        s += middle(46, "Klipper will restart", 15, RED)
        change = f"{self.before:.3f} → {self.after:.3f} mm"
        s += text(12, 75, label, 16, DIM) + text(308, 75, change, 16, ACC, "end", True)
        if self.surface:
            s += text(12, 100, fit(self.surface, 118, 15), 15, DIM)
            s += text(308, 100, f"{self.offset:+.3f} → 0.000 mm", 15, FG, "end", True)
            s += text(12, 124, "Sheet ref.", 14, DIM) + text(
                308, 124, f"{self.reference:.3f} → {self.after:.3f} mm", 14, FG, "end"
            )
        else:
            s += middle(111, f"Live offset {self.offset:+.3f} → 0.000 mm", 15)
        s += middle(153, "Press to save and restart" if yes else "Turn right to save", 14, ACC)
        return s + buttons(("Keep", "Save & restart"), int(yes))


class Offset:
    def __init__(self):
        self.i = 3
        self.returning = False
        self.pending = None
        self.expected = None
        self.sent = 0
        self.armed = 0
        self.note = ""
        self.guard = None
        self.home_focus = False
        self.homing = None
        self.axes = ""
        self.busy_until = 0
        self.ticket = None
        self.clear_review()

    def enter(self, d):
        self.clear_review()
        self.i = 3
        self.note = ""
        self.armed = 0
        self.returning = False
        self.guard = None
        self.observe(d)

    def home(self, win, d, active):
        reason = motion_block(d)
        if reason or self.pending or time.monotonic() < self.busy_until:
            self.clear_review()
            self.note = reason or "Wait for printer"
            return
        if not self.home_review:
            self.home_review = True
            self.yes = False
            self.review_until = time.monotonic() + 15
            self.note = ""
            return
        confirmed = self.yes and time.monotonic() < self.review_until
        self.clear_review()
        if not confirmed:
            return
        try:
            fresh = get_data()
            axes = fresh["toolhead"]["homed_axes"]
            if (
                not active()
                or win.dialogs
                or win.popup_message
                or win.keyboard
                or fresh.get("virtual_sdcard", {}).get("is_active") is not False
                or not isinstance(axes, str)
                or axes != self.axes
                or motion_block(fresh)
                or zcontext(fresh) != self.guard
            ):
                self.note = "Status changed · Review again"
                return
        except Exception:
            self.note = "Check printer status"
            return
        self.home_ack = False
        ticket = self.homing = object()
        self.home_deadline = time.monotonic() + 180

        def done(reply, *args):
            if self.homing is not ticket or self.home_ack:
                return False
            if not isinstance(reply, dict) or "error" in reply or "result" not in reply:
                self.homing = None
                self.note = "Homing failed · Check Klipper"
            else:
                self.home_ack = True
                self.home_deadline = time.monotonic() + 10
            return False

        try:
            if not win._ws.api.gcode_script("G28", done):
                done(None)
        except Exception:
            done(None)

    def home_draw(self, d):
        if self.home_review:
            return (
                middle(34, "Home all axes?", 21)
                + middle(73, "Clear the bed and travel path", 16, FG)
                + middle(100, "Z offset will stay open", 15, DIM)
                + middle(
                    148, "Press to home X, Y and Z" if self.yes else "Turn right to select Home All", 15, ACC
                )
                + buttons(("Cancel", "Home All"), int(self.yes))
            )
        busy = bool(self.homing)
        body = ("" if busy else back_arrow(self.returning)) + text(34, 25, "Z offset", 19, FG, "start", True)
        if not busy:
            body += self.save_button()
        z, surf, *_ = zcontext(d)
        body += text(14, 60, fit(surf or "Session", 168, 16), 16, DIM)
        body += text(304, 60, "—" if z is None else f"{z:+.3f} mm", 19, FG, "end", True)
        body += middle(92, "Homing…" if busy else "Home before adjusting Z", 17)
        for i, axis in enumerate("xyz"):
            x = 8 + i * 103
            ready = axis in self.axes
            body += rect(x, 106, 98, 34, BOX, 6)
            body += text(
                x + 49,
                129,
                axis.upper() + ("  ✓" if ready else "  —"),
                17,
                ACC if ready else DIM,
                "middle",
                True,
            )
        selected = self.home_focus and not busy
        body += rect(7, 153, 306, 45, ACC if selected else BOX, 7)
        body += middle(182, "Waiting for Klipper" if busy else "Home All", 18, BG if selected else FG)
        hint = (
            "Keep axes clear"
            if busy
            else "Press to return"
            if self.returning
            else self.note
            or ("Press to review Z offset" if self.saving else motion_block(d) or "Press to review homing")
        )
        return body + middle(225, hint, 14, RED if self.note and not busy else DIM)

    def save_button(self):
        return rect(248, 4, 66, 27, ACC if self.saving else BOX, 6) + text(
            281, 23, "Save", 15, BG if self.saving else ACC, "middle", True
        )

    def clear_review(self):
        self.home_review = False
        self.plan = None
        self.yes = False
        self.review_until = 0
        self.saving = False

    def move(self, delta):
        if self.homing or self.ticket:
            return
        self.armed = 0
        self.note = ""
        if self.plan or self.home_review:
            self.yes = delta > 0
            return
        if self.axes != "xyz":
            pos = 0 if self.returning else 2 if self.saving else 1
            pos = (pos + delta) % 3
            self.returning, self.home_focus, self.saving = pos == 0, pos == 1, pos == 2
            return
        # A hard stop at each end prevents wrapping between opposite steps.
        pos = self.i
        if self.saving:
            pos = len(STEPS)
        if self.home_focus:
            pos = len(STEPS) + 1
        if self.returning:
            pos = -1 if pos == 0 else len(STEPS) + 2
        pos += delta
        self.saving = pos == len(STEPS)
        self.home_focus = pos == len(STEPS) + 1
        self.returning = pos < 0 or pos > len(STEPS) + 1
        self.i = max(0, min(len(STEPS) - 1, pos))

    def save(self, win, d, active):
        if self.pending or time.monotonic() < self.busy_until:
            return
        plan = self.plan
        if plan and not self.yes:
            self.clear_review()
            self.saving = True
            return
        try:
            fresh = get_data(z_save=True)
            current = ZSave.read(fresh)
        except Exception as exc:
            self.clear_review()
            self.saving = True
            self.note = str(exc) if type(exc) is ValueError else "Check printer status"
            return

        def valid():
            return active() and not (win.dialogs or win.popup_message or win.keyboard)

        if (
            not valid()
            or zcontext(fresh) != self.guard
            or (plan and (current != plan or time.monotonic() >= self.review_until))
        ):
            self.clear_review()
            self.saving = True
            self.note = "Status changed · Review again"
            return
        if not plan:
            self.plan = current
            self.review_until = time.monotonic() + 20
            self.yes = False
            self.note = ""
            return
        self.clear_review()
        self.saving = True
        self.busy_until = time.monotonic() + 10
        self.note = "Checking calibration…"
        ticket = self.ticket = object()
        # KlipperScreen would otherwise present a second SAVE_CONFIG prompt
        # before we can verify the staged value and account for the sheet.
        panel = win.panels[win._cur_panels[-1]]
        previous = getattr(panel, "defer_save_config_prompt", False)
        panel.defer_save_config_prompt = True

        def restore():
            panel.defer_save_config_prompt = previous
            if self.ticket is ticket:
                failed()
            return False

        GLib.timeout_add_seconds(10, restore)

        def failed():
            panel.defer_save_config_prompt = previous
            self.note = "Check sheet and Z in Mainsail"
            self.busy_until = 0
            self.ticket = None
            return False

        def staged(reply, *args):
            if self.ticket is not ticket:
                return False
            self.ticket = None
            try:
                # Klipper has only staged the calibration so far. Never commit
                # another operation's edits or an unexpected rounded value.
                if (
                    not isinstance(reply, dict)
                    or "error" in reply
                    or "result" not in reply
                    or ZSave.read(get_data(z_save=True), staged=True) != plan
                    or time.monotonic() >= self.busy_until
                    or not valid()
                ):
                    return failed()
                self.note = "Restart requested · Verify Z"

                def done(result, *args):
                    if isinstance(result, dict) and "error" in result:
                        return failed()
                    return False

                if not win._ws.api.gcode_script(plan.script(), done):
                    return failed()
            except Exception:
                return failed()
            return False

        try:
            if not win._ws.api.gcode_script(plan.command, staged):
                failed()
        except Exception:
            failed()

    def draw(self, d):
        if self.plan:
            return self.plan.draw(self.yes)
        if self.home_review or self.homing or self.axes != "xyz":
            return self.home_draw(d)
        z, surf, eph, _, _, error = zcontext(d)
        delta = STEPS[self.i]
        persist = bool(surf and not eph)
        s = back_arrow(self.returning) + text(34, 25, "Z offset", 19, FG, "start", True)
        s += rect(152, 4, 90, 27, ACC if self.home_focus else BOX, 6)
        s += text(197, 23, "Home All", 15, BG if self.home_focus else DIM, "middle", True)
        s += self.save_button()
        s += rect(8, 36, 304, 63, BOX, 9)
        s += text(20, 56, fit("Current · " + (surf or "mm"), 145, 13), 13, DIM) + text(
            183, 56, "Saved" if self.saving and persist else "Proposed", 13, DIM
        )
        proposed = None if z is None or self.returning or self.saving or self.home_focus else z + delta / 1000
        if self.saving and persist:
            proposed = (
                d["save_variables"]["variables"]["bed_surfaces"]["available"].get(surf, {}).get("offset")
            )
        for x, v, c in [(18, z, FG), (179, proposed, ACC)]:
            s += text(x, 87, "—" if v is None else f"{v:+.3f}", 27, c, "start", True)
        s += icon("right", 139, 60, 23, DIM)
        s += middle(
            122,
            "Home X, Y and Z"
            if self.home_focus
            else "Review Z offset"
            if self.saving
            else "Back"
            if self.returning
            else "↓  Closer to bed"
            if delta < 0
            else "↑  Farther from bed",
            16,
            ACC,
        )
        for cell, j in enumerate((2, 3, 4, 5, 0, 1, 6, 7)):
            step = STEPS[j]
            x = 7 + cell % 4 * 77
            y = 132 + cell // 4 * 34
            selected = not self.home_focus and not self.saving and not self.returning and j == self.i
            s += rect(x, y, 74, 31, ACC if selected else BOX, 6) + text(
                x + 37, y + 21, step_format(step), 16, BG if selected else FG, "middle", True
            )
        now = time.monotonic()
        msg = error or ("Press to apply · Sheet auto-saves" if persist else "Press to apply · session")
        if self.note:
            msg = self.note
        if not error and abs(delta) >= 25:
            msg = "Press to confirm step"
        if self.armed > now:
            msg = "Press again to apply" + (" to sheet" if persist else "")
        if self.returning and not error and not self.note:
            msg = "Press to return"
        if self.saving:
            error = ""
            msg = self.note or (
                "Save after print"
                if d.get("print_stats", {}).get("state") in ("printing", "paused")
                else "Press to review · No movement"
            )
        if self.home_focus:
            msg = self.note or motion_block(d) or "Press to review homing"
        if self.pending:
            msg = "Checking offset…" if now - self.sent < 8 else "No reply · Check printer"
        return s + middle(225, msg, 14, RED if error or self.note else DIM)

    def observe(self, d):
        snap = zcontext(d)
        axes = d.get("toolhead", {}).get("homed_axes") or ""
        changed = self.axes != axes or self.guard is None
        self.axes = axes
        if self.homing:
            if self.home_ack and axes == "xyz" and not motion_block(d):
                self.homing = None
                self.i = 3
                self.guard = None
                changed = True
                self.note = ""
            elif time.monotonic() >= self.home_deadline:
                self.homing = None
                self.note = "Check homing status"
                self.guard = snap
                return True
            else:
                self.guard = snap
                return False
        if changed:
            self.clear_review()
            self.home_focus = axes != "xyz"
            self.returning = False
            self.armed = 0
            self.guard = snap
            return True
        if self.home_review and (
            time.monotonic() >= self.review_until or self.guard != snap or motion_block(d)
        ):
            self.clear_review()
            self.note = "Review homing again"
            self.guard = snap
            return True
        if self.plan and (time.monotonic() >= self.review_until or self.guard != snap):
            self.clear_review()
            self.saving = True
            self.note = "Review expired · Open again"
            self.guard = snap
            return True
        if (
            self.pending
            and self.expected is not None
            and snap[0] is not None
            and abs(snap[0] - self.expected) < 0.000001
            and not snap[-1]
        ):
            self.pending = self.expected = None
            self.guard = snap
            self.note = ""
        if self.guard != snap:
            self.guard = snap
            self.armed = 0
            return True
        return False

    def apply(self, win, d, active):
        snap = zcontext(d)
        if self.homing or self.ticket:
            return
        if self.home_focus:
            return self.home(win, d, active)
        if self.saving:
            return self.save(win, d, active)
        if (
            self.returning
            or self.pending
            or snap[-1]
            or snap != self.guard
            or time.monotonic() < self.busy_until
        ):
            return
        now = time.monotonic()
        delta = STEPS[self.i]
        self.note = ""
        if abs(delta) >= 25 and self.armed <= now:
            self.armed = now + 4
            return
        self.armed = 0
        ticket = object()
        self.pending = ticket
        self.sent = now

        def finish(reply, *args):
            if self.pending != ticket:
                return False
            if "error" in reply:
                self.pending = self.expected = None
                self.note = "Not applied · Check status"
            else:
                self.expected = round(snap[0] + delta / 1000, 6)
            return False

        def send(fresh):
            if (
                ticket != self.pending
                or not active()
                or snap != zcontext(fresh)
                or win.dialogs
                or win.popup_message
                or win.keyboard
                or time.monotonic() - now > 1.6
            ):
                return finish({"error": True})
            try:
                ok = win._ws.api.gcode_script(f"SET_GCODE_OFFSET Z_ADJUST={delta / 1000:+.3f} MOVE=1", finish)
                if not ok:
                    finish({"error": True})
            except Exception:
                finish({"error": True})
            return False

        def verify():
            try:
                fresh = get_data()
            except Exception:
                fresh = {}
            GLib.idle_add(send, fresh)

        threading.Thread(target=verify, daemon=True).start()
