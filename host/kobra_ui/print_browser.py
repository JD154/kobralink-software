"""Directory synchronization, model previews and metadata."""

import base64
import json
import math
import re
import time
from collections import OrderedDict

from compact_ui import ACC, BG, BOX, DIM, FG, icon, rect, text
from gi.repository import GLib

from .common import fit, list_header, width


class PrintDirectory:
    """Repair missed KlipperScreen file events without clearing the visible list."""

    def __init__(self):
        self.request = None
        self.reply = None
        self.next_check = 0

    @staticmethod
    def visible(panel):
        return tuple(
            (w, (bool(w.get_is_dir()), w.get_path()), (w.get_date(), w.get_size()))
            for w in panel.flowbox.get_children()
        )

    @staticmethod
    def listing(directory, data):
        if not isinstance(data, dict) or not all(isinstance(data.get(k), list) for k in ("files", "dirs")):
            return None
        items = {}
        for is_dir, group, key in ((True, "dirs", "dirname"), (False, "files", "filename")):
            for item in data[group]:
                if not isinstance(item, dict):
                    return None
                name = item.get(key)
                if not isinstance(name, str) or not name or "/" in name:
                    return None
                if name.startswith(".") or (not is_dir and not name.endswith((".gcode", ".gco", ".g"))):
                    continue
                if not all(isinstance(item.get(k), (int, float)) for k in ("modified", "size")):
                    return None
                path = directory + "/" + name
                if not is_dir:
                    path = path.removeprefix("gcodes/")
                items[is_dir, path] = item
        return items

    @staticmethod
    def reconcile(panel, visible, items):
        changed = clear_images = False
        files = panel._files
        # Initial metadata events can arrive before the directory response,
        # creating several GTK children for the same path. Keep one live row.
        kept = set()
        for child, key, version in visible:
            item = items.get(key)
            current = item and version == (item["modified"], item["size"])
            if current and key not in kept:
                kept.add(key)
                continue
            is_dir, path = key
            panel.flowbox.remove(child)
            if not is_dir and not current:
                clear_images = True
                if not item:
                    files.remove_file(path)
            changed = True
        if clear_images:
            panel._gtk.clear_file_image_cache()
        for key, item in items.items():
            is_dir, path = key
            version = item["modified"], item["size"]
            if not is_dir:
                meta = files.files.get(path) or {}
                if (meta.get("modified"), meta.get("size")) != version:
                    files.add_file(dict(item, path=path, root="gcodes"))
            if key in kept:
                continue
            child = panel.create_item(item)
            if child is not None:
                panel.flowbox.add(child)
                changed = True
        if changed:
            panel.set_sort()
            panel.flowbox.show_all()

    def update(self, p):
        # Called only on the active Print screen, on the GTK thread.
        if p.loading or p.showing_rename:
            self.request = self.reply = None
            self.next_check = 0
            return
        now = time.monotonic()
        if self.reply is not None:
            directory, before, data = self.reply
            self.reply = None
            if directory != p.cur_directory or self.visible(p) != before:
                # A push notification or navigation won the race.
                self.next_check = now + 0.5
            else:
                items = self.listing(directory, data)
                if items is not None:
                    self.reconcile(p, before, items)
        if now < self.next_check:
            return
        self.next_check = now + 5
        directory = p.cur_directory
        before = self.visible(p)
        ticket = self.request = object()

        def received(reply, *_):
            if self.request is ticket:
                self.request = None
                if isinstance(reply, dict) and "error" not in reply:
                    self.reply = (directory, before, reply.get("result"))
            return False

        try:
            p._screen._ws.api.get_dir_info(received, directory)
        except (OSError, RuntimeError):
            self.request = None


class PrintPreviews:
    """Use the same path as confirm_print. Late callbacks only update their own cache entry."""

    def __init__(self):
        self.cache = OrderedDict()
        self.loading = {}

    def image(self, p, path, meta):
        thumbs = meta.get("thumbnails")
        if not thumbs:
            return ""
        key = (path, meta.get("modified"), meta.get("size"), thumbs[0].get("relative_path"))
        now = time.monotonic()
        if key in self.cache:
            image, stamp = self.cache[key]
            if image or now - stamp < 20:
                self.cache.move_to_end(key)
                return image
        if key in self.loading and now - self.loading[key] < 6:
            return None
        self.loading[key] = now

        def ready(buf):
            if self.loading.get(key) != now:
                return False
            self.loading.pop(key, None)
            image = ""
            if buf is not None:
                try:
                    ok, data = buf.save_to_bufferv("png", [], [])
                    if ok:
                        image = base64.b64encode(data).decode("ascii")
                except (GLib.Error, TypeError, ValueError):
                    pass
            self.cache[key] = (image, time.monotonic())
            while len(self.cache) > 24:
                self.cache.popitem(last=False)
            return False

        try:
            p.load_image_async(path, 192, 192, callback=ready)
        except (KeyError, IndexError, OSError, TypeError, GLib.Error):
            ready(None)
        return None

    @staticmethod
    def name(r):
        if getattr(r.target, "_kb_action", "") != "confirm_print":
            return r.name
        stem = r.name.rsplit(".", 1)[0]
        # Hide the slicer suffix in the list only. The dialog keeps the original filename.
        name = re.split(r"_[0-9]+(?:\.[0-9]+)?mm_", stem, 1, flags=re.I)[0] or stem
        return name.replace("_", " ")

    @staticmethod
    def material(meta):
        raw = meta.get("filament_type")
        if isinstance(raw, str) and raw.startswith("["):
            try:
                raw = json.loads(raw)
            except ValueError:
                return "—"
        if not isinstance(raw, list):
            raw = str(raw or "").split(";")
        types = list(dict.fromkeys(str(x).strip() for x in raw if x and str(x).strip()))
        if not types:
            return "—"
        joined = " / ".join(types)
        if width(joined, 15, True) <= 99:
            return joined
        return fit(types[0], 67, 15, True) + f" +{len(types) - 1}" if len(types) > 1 else types[0]

    @staticmethod
    def version(r):
        match = re.search(r"_(\d+(?:\.\d+)?)mm_([^_]+)_.*?_(\d+(?:h|m|s)[\dhms]*)\.[^.]+$", r.name, re.I)
        return (match[1] + " " + match[2], match[3]) if match else ("", "")

    def draw(self, p, rows, index):
        row = rows[index]
        path = row.target._kb_item
        meta = p._files.files.get(path) or {}
        image = self.image(p, path, meta)
        body = list_header("Print", index, len(rows))
        body += rect(6, 35, 124, 118, "#74869a" if image else BOX, 7)
        if image:
            body += f'<image xmlns:xlink="http://www.w3.org/1999/xlink" x="8" y="36" width="120" height="116" preserveAspectRatio="xMidYMid meet" xlink:href="data:image/png;base64,{image}"/>'
        else:
            body += icon("Print", 52, 62, 32, DIM) + text(
                68, 116, "Loading…" if image is None else "No preview", 14, DIM, "middle"
            )

        def number(k):
            try:
                v = float(meta.get(k))
            except (TypeError, ValueError):
                return 0
            return v if math.isfinite(v) and v > 0 else 0

        secs = int(number("estimated_time"))
        h, rem = divmod(secs, 3600)
        m, s = divmod(rem, 60)
        duration = (f"{h}h {m:02}m" if h else f"{m}m {s:02}s") if secs else "—"
        layer, weight = number("layer_height"), number("filament_weight_total")
        material = self.material(meta)
        stats = (
            ("Material", material),
            ("Layer", f"{layer:g} mm" if layer else "—"),
            ("Time", duration),
            ("Weight", f"{weight:.3g} g" if weight else "—"),
        )
        for i, (key, val) in enumerate(stats):
            y = 55 + i * 29
            body += text(140, y, key, 14, DIM) + text(
                309, y, fit(val, 104, 15, True), 15, ACC if not i else FG, "end", True
            )
        start = max(0, min(index - 1, len(rows) - 3))
        visible = rows[start : start + 3]
        names = [self.name(r) for r in visible]
        versions = [self.version(r) for r in visible]
        for j, r in enumerate(visible, start):
            y = 158 + 27 * (j - start)
            selected = j == index
            if selected:
                body += rect(6, y, 308, 26, ACC, 5)
            name = names[j - start]
            variant, duration = versions[j - start]
            tag = ""
            if names.count(name) > 1:
                same = sum(n == name and v[0] == variant for n, v in zip(names, versions))
                tag = duration if same > 1 else variant
            tag = fit(tag, 113, 13, selected)
            space = width(tag, 13, selected) + 9 if tag else 0
            body += text(
                13,
                y + 19,
                fit(name, 278 - space, 15, selected),
                15,
                BG if selected else DIM,
                "start",
                selected,
            )
            if tag:
                body += text(286, y + 18, tag, 13, BG if selected else DIM, "end", selected)
            if selected:
                body += icon("right", 289, y + 4, 18, BG)
        return body
