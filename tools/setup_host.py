"""Linux host operations for the interactive installer."""

import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import tempfile
import time

from . import setup_status as status
from .flash import PORT, private_address

SOURCE = Path(__file__).resolve().parents[1] / "host"
ROOT = status.ROOT
UNIT = Path.home() / ".config/systemd/user" / status.SERVICE
SYSTEMCTL = ["systemctl", "--user"]


def require_host():
    if not sys.platform.startswith("linux"):
        raise RuntimeError("Run python3 kobralink.py on your Linux printer host for this action.")
    if os.geteuid() == 0:
        raise RuntimeError("Run setup as the Linux user who owns the display service, without sudo.")
    if (
        not shutil.which("systemctl")
        or subprocess.run(
            SYSTEMCTL + ["show-environment"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
        ).returncode
    ):
        raise RuntimeError("A working systemd user session is required. Log in as the service owner.")
    if ROOT.is_symlink() or (ROOT / "host").is_symlink() or UNIT.is_symlink():
        raise RuntimeError("Custom installation paths detected. Review the service manually.")
    if UNIT.exists() and UNIT.read_text() != (SOURCE / status.SERVICE).read_text():
        raise RuntimeError(
            "The installed service file differs from this release. Review it before continuing."
        )


def settings():
    path = ROOT / "host/link.json"
    if not UNIT.is_file() or not path.is_file():
        raise RuntimeError("Install the host service first with option 1.")
    config = json.loads(path.read_text())
    if (
        not isinstance(config, dict)
        or config.get("profile") not in ("standard", "afc4")
        or config.get("port") != PORT
    ):
        raise RuntimeError("Check your installed link.json settings.")
    private_address(config.get("host", ""))
    return config


def addresses():
    if not shutil.which("hostname"):
        return []
    result = subprocess.run(["hostname", "-I"], capture_output=True, text=True)
    choices = []
    for value in result.stdout.split():
        try:
            choices.append(str(private_address(value)))
        except ValueError:
            pass
    return choices


def check_binding(address, port):
    try:
        with socket.socket() as probe:
            probe.bind((address, port))
    except OSError as error:
        raise RuntimeError("Check the local LAN address and whether TCP 47652 is already in use.") from error


def check_job():
    result = status.moonraker("/printer/objects/query?print_stats=state")
    state = result.get("status", {}).get("print_stats", {}).get("state")
    if state in ("printing", "paused"):
        raise RuntimeError("A job is printing or paused. Wait until the printer is idle.")
    if not state:
        print("Printer state unavailable. Confirm the printer is idle before proceeding.")


def install_packages():
    packages = (SOURCE / "debian-packages.txt").read_text().split()
    subprocess.run(["sudo", "apt-get", "update"], check=True)
    subprocess.run(["sudo", "apt-get", "install", "--no-remove", *packages], check=True)


def install(address, profile):
    subprocess.run(["bash", str(SOURCE / "install.sh"), address, profile], check=True)


def write_settings(config):
    folder = ROOT / "host"
    with tempfile.NamedTemporaryFile(mode="w", dir=folder, delete=False) as stream:
        json.dump(config, stream)
    os.replace(stream.name, folder / "link.json")


def restart():
    subprocess.run(SYSTEMCTL + ["restart", status.SERVICE], check=True)
    for _ in range(60):
        if status.live_marker(ROOT / "host", "listening"):
            return
        time.sleep(1)
    raise RuntimeError("The bridge did not start within 60 seconds.")


def change_profile(config, profile):
    write_settings(dict(config, profile=profile))
    try:
        restart()
    except (OSError, subprocess.CalledProcessError, RuntimeError, KeyboardInterrupt):
        write_settings(config)
        print("Restored the previous profile. Restarting the service.")
        subprocess.run(SYSTEMCTL + ["restart", status.SERVICE], check=True)
        raise


def uninstall():
    # Only retire our own service. Keep the full installation in a private backup.
    if not UNIT.is_file() or UNIT.read_text() != (SOURCE / status.SERVICE).read_text():
        raise RuntimeError("No matching KobraLink service was found.")
    if not (ROOT / "host/bridge.py").is_file() or ROOT.is_symlink():
        raise RuntimeError("Unexpected installation layout. No files were moved.")
    backup = Path(tempfile.mkdtemp(prefix="kobralink-backup-", dir=ROOT.parent))
    print("Private backup folder:", backup)
    subprocess.run(SYSTEMCTL + ["disable", "--now", status.SERVICE], check=True)
    ROOT.rename(backup / "kobralink")
    try:
        UNIT.rename(backup / status.SERVICE)
    except OSError:
        (backup / "kobralink").rename(ROOT)
        raise
    subprocess.run(SYSTEMCTL + ["daemon-reload"], check=True)
    print("KobraLink removed. Keep the backup private. It includes your pairing key.")
