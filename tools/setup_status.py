"""Read-only diagnostics. This file can also run via python3 on SSH stdin."""

import http.client
import json
from pathlib import Path
import subprocess

SERVICE = "kobralink.service"
ROOT = Path.home() / ".local/share/kobralink"


def moonraker(path):
    connection = http.client.HTTPConnection("127.0.0.1", 7125, timeout=3)
    try:
        connection.request("GET", path)
        response = connection.getresponse()
        if response.status != 200:
            return {}
        return json.loads(response.read(65536))["result"]
    except (OSError, http.client.HTTPException, ValueError, KeyError, TypeError):
        return {}
    finally:
        connection.close()


def live_marker(folder, name):
    # A crash can leave a stale PID. Check which program actually owns it.
    try:
        pid = int((folder / name).read_text())
        args = Path(f"/proc/{pid}/cmdline").read_bytes().split(b"\0")
        return str(folder / "bridge.py").encode() in args
    except (OSError, ValueError):
        return False


def report():
    folder = ROOT / "host"
    info = moonraker("/server/info")
    if info:
        print("Moonraker    Online   |   Klipper", info.get("klippy_state", "unknown"))
    else:
        print("Moonraker    No local API response. Check 127.0.0.1:7125 and API access.")
    result = subprocess.run(["systemctl", "--user", "is-active", SERVICE], capture_output=True, text=True)
    print("Service     ", result.stdout.strip() or "User systemd unavailable")
    if result.returncode:
        print("Check your installation account and journalctl --user -u kobralink.service -n 40")
    elif live_marker(folder, "connected"):
        print("Display      Connected. The S2 acknowledged a frame in this session.")
    elif live_marker(folder, "listening"):
        print("Display      Waiting for the first frame acknowledgement.")
        print("Check S2 power, pairing, Wi-Fi and TCP 47652. Retry after the S2 starts.")
    else:
        print("Display      Bridge not ready. Check the service log and try again.")


if __name__ == "__main__":
    report()
