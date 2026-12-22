"""On-demand WLED controls. All device I/O runs outside the GTK thread."""

import http.client
import ipaddress
import json
import threading
import time
from dataclasses import dataclass, replace


class NotConfigured(Exception):
    pass


def request(endpoint, path, body=None):
    conn = http.client.HTTPConnection(*endpoint, timeout=1.6)
    try:
        if body is None:
            conn.request("GET", path)
        else:
            conn.request("POST", path, json.dumps(body), {"Content-Type": "application/json"})
        response = conn.getresponse()
        if response.status != 200:
            raise OSError("Unexpected HTTP response")
        return json.loads(response.read(1048576))
    finally:
        conn.close()


def discover():
    config = request(("127.0.0.1", 7125), "/server/config")["result"]["config"]
    strips = [cfg for k, cfg in config.items() if k.startswith("wled ")]
    cfg = config.get("wled leds") or (strips[0] if len(strips) == 1 else {})
    if cfg.get("type", "http") != "http" or cfg.get("protocol", "http") != "http":
        raise NotConfigured
    try:
        addr = ipaddress.IPv4Address(cfg.get("address"))
        port = int(cfg.get("port", 80))
    except (ValueError, TypeError):
        raise NotConfigured
    private = ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")
    if not any(addr in ipaddress.ip_network(block) for block in private) or not 1 <= port <= 65535:
        raise NotConfigured
    return str(addr), port


def title(value, fallback):
    name = " ".join(str(value or "").replace("_", " ").split())
    return name[:1].upper() + name[1:] if name else fallback


@dataclass(frozen=True)
class Zone:
    id: int
    name: str
    start: int
    stop: int
    on: bool
    bri: int
    color: str
    effect: int


@dataclass(frozen=True)
class State:
    on: bool
    bri: int
    preset: int
    zones: tuple

    def zone(self, number):
        return next((z for z in self.zones if z.id == number), None)


def read_state(endpoint):
    return parse_state(request(endpoint, "/json/state"))


def parse_state(raw):
    zones = []
    for s in raw["seg"]:
        if s["stop"] <= s["start"]:
            continue
        number = int(s["id"])
        rgb = bytes(s["col"][0][:3]).hex().upper()
        zones.append(
            Zone(
                number,
                title(s.get("n"), f"Zone {number + 1}"),
                s["start"],
                s["stop"],
                s["on"],
                int(s["bri"]),
                rgb,
                int(s["fx"]),
            )
        )
    return State(raw["on"], int(raw["bri"]), int(raw.get("ps", -1)), tuple(zones))


def read_presets(endpoint):
    try:
        raw = request(endpoint, "/presets.json")
        return {
            int(k): title(v.get("n"), "Preset " + k)
            for k, v in raw.items()
            if k.isdecimal() and 1 <= int(k) <= 250 and isinstance(v, dict)
        }
    except (OSError, ValueError, AttributeError, http.client.HTTPException):
        return {}


def percent(bri):
    return max(1, min(100, round(bri * 100 / 255)))


def payload(zone, field, value):
    if field == "preset" and zone is None and 1 <= value <= 250:
        return {"ps": value}
    if field == "power" and type(value) is bool:
        change = {"on": value}
    elif field == "brightness" and 1 <= value <= 100:
        change = {"bri": (value * 255 + 50) // 100}
    elif field == "color" and zone is not None and len(value) == 6:
        change = {"fx": 0, "pal": 0, "frz": False, "col": [[*bytes.fromhex(value), 0]]}
    else:
        raise ValueError("Invalid lighting control")
    return change if zone is None else {"seg": [{"id": zone, **change}]}


def apply(endpoint, expected, zone, field, value):
    # Printer automation can change the active preset and repurpose a segment ID.
    before = read_state(endpoint)
    if before != expected:
        return before, "Lights changed · Try again"
    if field == "live":
        # Use the original 8-bit level on cancel, even if the UI rounded the percent.
        if not 1 <= value <= 255:
            raise ValueError("Invalid brightness")
        target = before if zone is None else before.zone(zone)
        if not before.on or not target or not target.on:
            return before, "Lights changed · Try again"
        data = {"bri": value} if zone is None else {"seg": [{"id": zone, "bri": value}]}
        response = request(endpoint, "/json/state", dict(data, tt=0, v=True))
        raw = response.get("state", response)
        after = parse_state(raw) if "seg" in raw else read_state(endpoint)
        # WLED may clear the active preset on a manual adjustment.
        updated = replace(target, bri=value)
        wanted = (
            updated
            if zone is None
            else replace(before, zones=tuple(updated if z.id == zone else z for z in before.zones))
        )
        if after != wanted and after != replace(wanted, preset=-1):
            return after, "Lights changed · Check WLED"
        return after, ""
    request(endpoint, "/json/state", payload(zone, field, value))
    for delay in (0.15, 0.45):
        time.sleep(delay)
        after = read_state(endpoint)
        target = after if zone is None else after.zone(zone)
        if target and (
            (field == "preset" and after.preset == value)
            or (field == "power" and target.on == value)
            or (field == "brightness" and percent(target.bri) == value)
            or (field == "color" and target.color == value and target.effect == 0)
        ):
            return after, "Applied"
    return after, "Check WLED · Not verified"


@dataclass
class BrightnessEdit:
    zone: object
    original: int
    expected: State
    desired: int
    leaving: bool = False
    next_send: float = 0
    timer: bool = False


class Lights:
    def __init__(self, ui):
        self.ui = ui
        self.endpoint = self.state = self.zone_id = None
        self.presets = {}
        self.busy = self.writing = False
        self.pending = None
        self.error = self.note = ""
        self.until = self.next_read = 0
        self.draft = None
        self.live = None
        self.levels = ()
        self.palette = (
            ("Warm white", "FFE0A0"),
            ("White", "FFFFFF"),
            ("Cool white", "D6EDFF"),
            *ui.PALETTE[3:],
        )

    def refresh(self, change=None):
        if self.busy:
            return
        self.busy = True
        self.writing = change is not None
        endpoint, presets = self.endpoint, self.presets

        def worker():
            addr, scenes = endpoint, presets
            note = error = ""
            try:
                if addr is None:
                    addr = discover()
                if change is not None:
                    state, note = apply(addr, *change)
                else:
                    state = read_state(addr)
                if endpoint is None:
                    scenes = read_presets(addr)
            except NotConfigured:
                state, error = None, "Check Moonraker WLED config"
            except Exception:
                state, error = None, "WLED unavailable"
            self.ui.GLib.idle_add(
                self.complete, addr, scenes, state, note, error, bool(change and change[2] == "live")
            )

        threading.Thread(target=worker, daemon=True).start()

    def complete(self, addr, presets, state, note, error, preview=False):
        self.busy = self.writing = False
        self.endpoint = addr if state else None
        self.presets, self.state, self.error = presets, state, error
        if self.live:
            if not state or note or (not preview and state != self.live.expected):
                self.live = None
                note = note or "Lights changed · Try again"
            else:
                self.live.expected = state
                self.send_level()
        if note or error:
            self.note, self.until = note, time.monotonic() + 2.5
        self.next_read = time.monotonic() + (2 if state else 5)
        if self.pending:
            change, self.pending = self.pending, None
            if state and state == change[0]:
                self.refresh(change)
            elif state:
                self.note, self.until = "Lights changed · Try again", time.monotonic() + 3
        return False

    def send_level(self):
        # One request at a time. Fast turns replace the pending level instead of
        # building a queue of intermediate writes behind a slow controller.
        edit = self.live
        if not edit or self.busy:
            return
        target = edit.expected if edit.zone is None else edit.expected.zone(edit.zone)
        if edit.desired == target.bri:
            if edit.leaving:
                self.live = None
            return
        now = time.monotonic()
        if now < edit.next_send:
            if not edit.timer:

                def flush():
                    edit.timer = False
                    if self.live is edit:
                        self.send_level()
                    return False

                edit.timer = True
                self.ui.GLib.timeout_add(int((edit.next_send - now) * 1000) + 1, flush)
            return
        edit.next_send = now + 0.085
        self.refresh((edit.expected, edit.zone, "live", edit.desired))

    def turn_level(self, index, delta):
        edit = self.live
        end = len(self.levels) - 1
        # Stop at the endpoints. Overshooting 100% must never jump to 1%.
        if index == self.ui.BACK:
            index = 0 if percent(edit.desired) == self.levels[0] else end
            return index if (index == 0) == (delta > 0) else self.ui.BACK
        if (index == 0 and delta < 0) or (index == end and delta > 0):
            return self.ui.BACK
        index = min(end, max(0, index + delta))
        value = self.levels[index]
        edit.desired = edit.original if value == percent(edit.original) else (value * 255 + 50) // 100
        self.send_level()
        return index

    def finish_level(self, cancel=False):
        if self.live:
            if cancel:
                self.live.desired = self.live.original
            self.live.leaving = True
            self.send_level()

    def items(self, view):
        if not self.busy and time.monotonic() >= self.next_read:
            self.refresh()
        state = self.state
        if view.page == "Lights brightness" and not self.live:
            view.pop()
        if self.draft and state != self.draft:
            if view.page == "Lights color":
                view.pop()
                self.note, self.until = "Lights changed · Try again", time.monotonic() + 3
            self.draft = None
        if not state or not state.on or (self.zone_id is not None and not state.zone(self.zone_id)):
            while view.page not in ("Lights", "Lights presets") and view.route:
                view.pop()
            self.zone_id = None
        if not state:
            if view.page == "Lights presets":
                view.pop()
            return ("Retry",)
        if view.page == "Lights presets":
            return tuple(sorted(self.presets))
        if view.page == "Lights brightness":
            return self.levels
        if view.page == "Lights color":
            return tuple(code for _, code in self.palette)
        if view.page == "Lights zone":
            return ("Power", "Brightness", "Color") if state.zone(self.zone_id).on else ("Power",)
        self.zone_id = None
        rows = ["Power"]
        if state.on:
            rows.append("Brightness")
        if self.presets:
            rows.append("Presets")
        if state.on:
            rows.extend(z.id for z in state.zones)
        return tuple(rows)

    def activate(self, view, choice):
        if choice == "Retry":
            self.refresh()
            return
        if view.page == "Lights brightness":
            self.finish_level()
            view.pop()
            return
        if self.live or self.writing or self.pending or not self.state:
            return
        self.note = ""
        target = self.state if self.zone_id is None else self.state.zone(self.zone_id)
        if view.page == "Lights presets":
            change = (self.state, None, "preset", choice)
        elif view.page == "Lights color":
            change = (self.draft, self.zone_id, "color", choice)
        elif choice == "Power":
            change = (self.state, self.zone_id, "power", not target.on)
            # Some off presets lower brightness and replace the segment layout.
            if self.zone_id is None and not target.on and self.presets.get(self.state.preset) == "Off":
                default = next((k for k, name in self.presets.items() if name == "Default"), None)
                if default:
                    change = (self.state, None, "preset", default)
        elif choice == "Brightness":
            self.live = BrightnessEdit(self.zone_id, target.bri, self.state, target.bri)
            start = percent(target.bri)
            self.levels = tuple(sorted({1, start, *range(5, 101, 5)}))
            view.push("Lights brightness", self.levels.index(start))
            return
        elif choice == "Color":
            self.draft = self.state
            focus = next((i for i, (_, c) in enumerate(self.palette) if c == target.color), 0)
            view.push("Lights color", focus)
            return
        elif choice == "Presets":
            ids = sorted(self.presets)
            view.push("Lights presets", ids.index(self.state.preset) if self.state.preset in ids else 0)
            return
        else:
            self.zone_id = choice
            view.push("Lights zone")
            return
        self.draft = None
        if choice != "Power":
            view.pop()
        if self.busy:
            self.pending = change
        else:
            self.refresh(change)

    def draw(self, view, items):
        u, i, page = self.ui, view.index, view.page
        text, rect, ink, dim, accent, bg = u.text, u.rect, u.FG, u.DIM, u.ACC, u.BG
        state = self.state
        zone = state.zone(self.zone_id) if state else None
        name = zone.name if zone else "Lights"
        title = {
            "Lights presets": "Presets",
            "Lights brightness": "Brightness",
            "Lights color": "Solid color",
        }.get(page, name)
        s = u.back_arrow(i == u.BACK) + text(35, 26, u.clip(title, 16), 18, ink, "start", True)
        subtitle = "WLED" if not zone else "Zone"
        if page in ("Lights brightness", "Lights color"):
            subtitle = zone.name if zone else "All lights"
        s += text(310, 25, u.clip(subtitle, 12), 14, accent, "end")
        if not state:
            s += text(160, 105, self.error or "Connecting to WLED…", 17, dim, "middle")
            if self.busy:
                return s
            return s + u.buttons(("Retry",), i)
        if page == "Lights brightness":
            current = percent(self.live.original)
            value = percent(self.live.desired)
            s += text(160, 99, f"{value}%", 44, accent, "middle", True)
            s += rect(16, 121, 288, 12, u.BOX, 6) + rect(16, 121, max(4, value * 2.88), 12, accent, 6)
            info = f"Start · {current}%"
            if zone:
                info += f"     Master · {percent(state.bri)}%"
            s += text(160, 170, info, 16, dim, "middle")
            hint = "Live · Press to keep"
        elif page == "Lights color":
            for j, (_, code) in enumerate(self.palette):
                x, y = 8 + j % 6 * 52, 43 + j // 6 * 46
                if i == j:
                    s += rect(x, y, 46, 42, accent, 6) + rect(x + 2, y + 2, 42, 38, bg, 5)
                s += u.swatch(x + 5, y + 5, 36, 32, code)
            if i != u.BACK:
                s += text(160, 201, self.palette[i][0], 16, ink, "middle", True)
            hint = "Press to replace effect"
        else:
            start = min(max(0, i - 2), max(0, len(items) - 5))
            for j in range(start, min(len(items), start + 5)):
                key = items[j]
                y = 40 + (j - start) * 34
                selected = j == i
                fg = bg if selected else ink
                s += rect(6, y, 308, 31, accent if selected else u.BOX, 6)
                x, value, chip = 15, "", ""
                if page == "Lights presets":
                    label = self.presets[key]
                    value = "Active" if state.preset == key else f"#{key}"
                elif isinstance(key, int):
                    row = state.zone(key)
                    label, chip = row.name, row.color
                    value = f"{percent(row.bri)}%" if row.on else "Off"
                else:
                    label = key
                    if key == "Power":
                        value = "On" if (zone or state).on else "Off"
                    elif key == "Brightness":
                        value = f"{percent((zone or state).bri)}%"
                    elif key == "Presets":
                        value = self.presets.get(state.preset, "Custom")
                    elif key == "Color":
                        chip, value = zone.color, "Effect" if zone.effect else "Solid"
                if chip:
                    s += u.swatch(14, y + 6, 19, 19, chip, fg)
                    x = 41
                s += text(
                    x,
                    y + 21,
                    u.clip(label, 20 if page == "Lights presets" else 14),
                    15,
                    fg,
                    "start",
                    selected,
                )
                s += text(291, y + 21, u.clip(value, 17), 14, fg if selected else dim, "end")
                if key != "Power" and page != "Lights presets":
                    s += u.icon("right", 292, y + 8, 15, fg)
            hint = "Press to open"
            if i != u.BACK and items[i] == "Power":
                hint = "Press to turn off" if (zone or state).on else "Press to turn on"
            if page == "Lights presets":
                hint = f"{max(0, i + 1)}/{len(items)} · Press to apply"
        if i == u.BACK:
            hint = "Discard changes" if page in ("Lights brightness", "Lights color") else "Back"
        if page == "Lights brightness" and i == u.BACK:
            hint = f"Press to restore {current}%"
        elif page != "Lights brightness" and (self.live or self.writing or self.pending):
            hint = "Applying…"
        elif self.note and time.monotonic() < self.until:
            hint = self.note
        return s + text(160, 230, hint, 14, dim, "middle")
