"""Use sliced layer boundaries when Klipper has no live layer counter."""

from bisect import bisect_right
from concurrent.futures import ThreadPoolExecutor
import http.client
import json
from pathlib import Path
import re
import time


# Match whole comments only. OrcaSlicer also writes "; layer_change_gcode = ..."
# in the settings footer. That is not a new layer.
MARKER = re.compile(rb";[ \t]*(LAYER_CHANGE|CHANGE_LAYER|LAYER:[ \t]*[0-9]+)[ \t]*\r?\n")


def gcode_root():
    conn = http.client.HTTPConnection("127.0.0.1", 7125, timeout=2)
    try:
        conn.request("GET", "/server/files/roots")
        response = conn.getresponse()
        if response.status != 200:
            raise OSError("Moonraker file roots unavailable")
        roots = json.loads(response.read(65536))["result"]
        return next(Path(root["path"]) for root in roots if root["name"] == "gcodes")
    finally:
        conn.close()


def boundaries(name, size):
    if Path(name).is_absolute() or ".." in Path(name).parts:
        return ()
    root = gcode_root().resolve(strict=True)
    path = (root / name).resolve(strict=True)
    if root not in path.parents or not path.is_file() or path.stat().st_size != size:
        return ()
    offsets = []
    style = None
    # File positions are bytes, including UTF-8 comments and CRLF line endings.
    with path.open("rb") as file:
        line_start = True
        while chunk := file.read(256 * 1024):
            start = file.tell() - len(chunk)
            if not chunk.endswith(b"\n"):
                chunk += file.readline(256)
            for match in MARKER.finditer(chunk):
                at_start = chunk[match.start() - 1] == 10 if match.start() else line_start
                if not at_start:
                    continue
                kind = match[1].split(b":", 1)[0]
                if style is None:
                    style = kind
                if kind == style:
                    offsets.append(start + match.end())
            line_start = chunk.endswith(b"\n")
            if len(offsets) > 100000:
                return ()
        if file.tell() != size:
            return ()
    return offsets


class LayerIndex:
    """Run one background scan per job, outside GTK and the status poller."""

    def __init__(self):
        self.worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix="layers")
        self.key = self.task = None
        self.retry = self.elapsed = 0

    def update(self, data):
        ps = data.get("print_stats") or {}
        sd = data.get("virtual_sdcard") or {}
        counter = ps.get("info") or {}
        name, size = ps.get("filename"), sd.get("file_size")
        elapsed = ps.get("total_duration") or 0
        key = None
        if (
            ps.get("state") in ("printing", "paused")
            and name
            and size
            and (counter.get("current_layer") is None or not counter.get("total_layer"))
        ):
            key = (name, size)
        if key != self.key or elapsed < self.elapsed:
            if self.task:
                self.task.cancel()
            self.key, self.task, self.retry = key, None, 0
        self.elapsed = elapsed
        if not key:
            return
        if self.task is None and time.monotonic() >= self.retry:
            self.task = self.worker.submit(boundaries, name, size)
        if not self.task or not self.task.done():
            return
        try:
            offsets = self.task.result()
        except Exception:
            # An inaccessible file must not interrupt temperature or motion updates.
            self.task, self.retry = None, time.monotonic() + 30
            return
        position = sd.get("file_position")
        if offsets and isinstance(position, int) and 0 <= position <= size:
            data["sliced_layers"] = (bisect_right(offsets, position), len(offsets))


def layer_label(panel, data):
    ps = data.get("print_stats") or {}
    counter = ps.get("info") or {}
    current = counter.get("current_layer")
    indexed, count = data.get("sliced_layers", (None, None))
    metadata = getattr(panel, "file_metadata", None) or {}
    if getattr(panel, "filename", None) != ps.get("filename"):
        metadata = {}
    total = counter.get("total_layer") or metadata.get("layer_count") or count
    if current is None and count and count == total:
        current = indexed
    if current is not None:
        return f"{current}/{total or '—'}"
    if getattr(panel, "filename", None) == ps.get("filename") and not count:
        label = getattr(panel, "labels", {}).get("layer")
        if label:
            value = label.get_text().replace(" ", "").strip()
            if re.fullmatch(r"\d+/\d+", value):
                return value
    return f"—/{total}" if total else "—"
