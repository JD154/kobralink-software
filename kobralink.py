"""Interactive KobraLink setup. Run with Python 3 from the extracted release."""

import getpass
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

from tools import flash, setup_host as host, setup_status as status

ROOT = Path(__file__).resolve().parent
LINUX = sys.platform.startswith("linux")
PIO = "6.2.0"


class Back(Exception):
    """Cancel a menu action before applying changes."""


def ask(label, default=""):
    hint = f" [{default}]" if default else ""
    value = input(f"{label}{hint}: ").strip() or default
    if value == "0" or not value:
        raise Back
    return value


def confirmed(label):
    while True:
        value = ask(label + " (y/n)", "n").lower()
        if value in ("yes", "y", "no", "n"):
            return value in ("yes", "y")
        print("Enter y or n.")


def profile(current="standard"):
    print("\n  1   Standard   Single extruder and heated bed")
    print("  2   AFC        Four physical lanes named lane1 through lane4")
    while True:
        choice = ask("Printer profile", "2" if current == "afc4" else "1").lower()
        if choice in ("1", "standard"):
            return "standard"
        if choice in ("2", "afc4"):
            return "afc4"
        print("Choose 1 or 2.")


def install_host():
    host.require_host()
    if host.UNIT.exists():
        print("Already installed. Use 2 to change profiles or 5 to update.")
        return
    choices = host.addresses()
    if choices:
        print("Local addresses:", ", ".join(choices))
    print("Use the stable LAN address the S2 can reach. In a bridged LXC, use the container IP.")
    while True:
        try:
            address = str(flash.private_address(ask("Host IPv4", choices[0] if len(choices) == 1 else "")))
            host.check_binding(address, flash.PORT)
            break
        except (ValueError, RuntimeError) as error:
            print(error)
    selected = profile()
    apt = bool(shutil.which("apt-get")) and confirmed("Install system dependencies with sudo and APT?")
    if not apt:
        print("Using existing system dependencies. See docs/setup.md for the required packages.")
    linger = bool(shutil.which("loginctl")) and confirmed(
        "Start user services at boot without login? This enables lingering for your account."
    )
    print(f"\nInstall {selected} on {address}:{flash.PORT} under {host.ROOT}")
    print("The installer downloads a pinned KlipperScreen and enables kobralink.service.")
    host.check_job()
    if not confirmed("Install now?"):
        raise Back
    if apt:
        host.install_packages()
    host.install(address, selected)
    print(f"Next, run option 3 on your USB computer. Use {getpass.getuser()}@{address} for SSH.")
    if linger:
        try:
            subprocess.run(["sudo", "loginctl", "enable-linger", getpass.getuser()], check=True)
        except (subprocess.CalledProcessError, OSError):
            print("Service installed. Could not enable lingering. See docs/setup.md for startup at boot.")


def configure():
    host.require_host()
    config = host.settings()
    print("Current profile:", config["profile"])
    selected = profile(config["profile"])
    if selected == config["profile"]:
        print("Profile unchanged.")
        return
    host.check_job()
    if not confirmed(f"Switch to {selected} and restart the display service?"):
        raise Back
    host.change_profile(config, selected)
    print("Profile changed. The display will reconnect automatically.")


def update():
    host.require_host()
    config = host.settings()
    address, selected = config["host"], config["profile"]
    host.check_binding(address, 0)
    host.check_job()
    print("Update the Linux host from this source folder:", ROOT)
    print(f"Preserve {address}, {selected}, pairing key, favorites and KlipperScreen.conf.")
    print("Use a freshly downloaded release. This action does not flash the S2.")
    if not confirmed("Apply this release and restart the display service?"):
        raise Back
    host.install(address, selected)


def uninstall():
    host.require_host()
    if not host.UNIT.is_file():
        print("No installed KobraLink user service found.")
        return
    host.check_job()
    print("Stop and unregister kobralink.service. Move its installation to a private backup.")
    print("This includes the pairing key. A new install creates a new key and requires pairing again.")
    print("Klipper, Moonraker, system packages, lingering and the ESP32 remain unchanged.")
    if ask("Type UNINSTALL to confirm") != "UNINSTALL":
        raise Back
    host.uninstall()


def server():
    if not shutil.which("ssh"):
        raise RuntimeError("Install the OpenSSH client on this computer first.")
    print("Use the Linux service account and private LAN IP. Verify the host fingerprint on first use.")
    while True:
        value = ask("SSH destination (user@private-ipv4)")
        try:
            flash.server_address(value)
            return value
        except ValueError as error:
            print(error)


def diagnostics():
    if LINUX and not confirmed("Check a different host over SSH?"):
        status.report()
        return
    target = server()
    # Do not open the single-client display socket, even for a TCP reachability check.
    subprocess.run(
        ["ssh", "-T", "-o", "ConnectTimeout=10", target, "python3", "-"],
        input=Path(status.__file__).read_bytes(),
        check=True,
    )


def platformio_python():
    if not (3, 11) <= sys.version_info[:2] <= (3, 13):
        raise RuntimeError("Use Python 3.11 to 3.13 for USB setup.")
    folder = ROOT / ".kobralink-venv"
    python = folder / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    for candidate in (python, Path(sys.executable)):
        if (
            candidate.is_file()
            and subprocess.run(
                [
                    str(candidate),
                    "-c",
                    f"import importlib.metadata as m; raise SystemExit(m.version('platformio') != '{PIO}')",
                ],
                stderr=subprocess.DEVNULL,
            ).returncode
            == 0
        ):
            return str(candidate)
    if not confirmed(f"Install PlatformIO {PIO} in an isolated .kobralink-venv folder?"):
        raise Back
    subprocess.run([sys.executable, "-m", "venv", str(folder)], check=True)
    subprocess.run([str(python), "-m", "pip", "install", f"platformio=={PIO}"], check=True)
    return str(python)


def choose_port(python):
    print("Disconnect external power. Connect the S2 over USB. Never select the printer controller.")
    print("Hold BOOT (0), tap RST, then release BOOT.")
    if not confirmed("Ready to list serial ports?"):
        raise Back
    while True:
        listing = (
            "import json; from serial.tools.list_ports import comports; "
            "print(json.dumps([(p.device, p.description) for p in sorted(comports())]))"
        )
        result = subprocess.run([python, "-c", listing], capture_output=True, text=True, check=True)
        ports = json.loads(result.stdout)
        for i, (name, description) in enumerate(ports, 1):
            print(f"  {i}   {name}   {description}")
        if not ports:
            print("No serial ports detected. Check your cable and boot mode.")
        choice = ask("S2 port number, device path or R to rescan")
        if choice.lower() == "r":
            continue
        if choice.isdecimal() and 1 <= int(choice) <= len(ports):
            choice = ports[int(choice) - 1][0]
        if re.fullmatch(r"COM[1-9][0-9]*", choice, re.I) or choice.startswith("/dev/"):
            return choice
        print("Choose a listed number or enter a port such as COM3 or /dev/ttyACM0.")


def firmware():
    print("\n  1   Build and check only    No device access")
    print("  2   Build, pair and flash   LOLIN S2 Mini, 4 MB")
    mode = ask("Firmware action", "1")
    if mode not in ("1", "2"):
        raise ValueError("Choose 1 or 2.")
    print("The first build downloads the ESP32 toolchain.", flush=True)
    python = platformio_python()
    args = ["--check"]
    if mode == "2":
        target = server()
        port = choose_port(python)
        print(f"Target {port}   |   Host {target}   |   Type FLASH only after checking the port.")
        args = ["--server", target, "--port", port]
    try:
        subprocess.run([python, str(ROOT / "tools/flash.py"), *args], check=True)
    except subprocess.CalledProcessError:
        if not LINUX:
            print("If the compiler cannot start, use another USB computer or a Linux host with USB access.")
        raise
    if mode == "2":
        print("Use option 4 after the S2 reconnects.")


ACTIONS = {
    "1": ("Install host service", install_host),
    "2": ("Configure printer profile", configure),
    "3": ("Build or flash ESP32-S2", firmware),
    "4": ("Test connection", diagnostics),
    "5": ("Update KobraLink host", update),
    "6": ("Uninstall host service", uninstall),
}


def main():
    while True:
        print("\n  KobraLink Setup\n  " + "-" * 48)
        if LINUX:
            print("  Linux  /  Run as the display service owner")
            if host.UNIT.is_file():
                try:
                    config = host.settings()
                    print(f"  Installed   {config['host']}:{flash.PORT}   {config['profile']}")
                except (OSError, ValueError, RuntimeError):
                    print("  Installed   Check link.json in the service directory")
        else:
            print("  USB workstation  /  Run host actions on Linux")
        for number, (title, _) in ACTIONS.items():
            hint = "   [Linux host]" if not LINUX and number in "1256" else ""
            print(f"  {number}   {title}{hint}")
        print("  0   Exit\n")
        try:
            choice = input("Select an option: ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            return
        if choice in ("0", "q", "Q"):
            return
        if choice not in ACTIONS:
            print("Choose a number from 0 to 6.")
            continue
        title, action = ACTIONS[choice]
        print(f"\n  {title}   /   0 to go back\n")
        try:
            action()
        except Back:
            print("Cancelled.")
        except EOFError:
            return
        except KeyboardInterrupt:
            print("\nInterrupted. Check the current state before retrying.")
        except subprocess.CalledProcessError as error:
            print(f"Setup stopped (exit code {error.returncode}). Review the output above.")
        except (OSError, ValueError, RuntimeError) as error:
            print(f"Setup stopped. {error}")


if __name__ == "__main__":
    main()
