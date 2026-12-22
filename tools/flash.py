"""Build and provision one supported S2 Mini. Never build Wi-Fi secrets into the app."""
import argparse
import getpass
import hmac
import ipaddress
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile


ROOT = Path(__file__).resolve().parents[1]
APP = 0x10000
CONFIG = 0x14F000
PORT = 47652
BOARD = "lolin_s2_mini"


def private_address(value):
    try:
        address = ipaddress.IPv4Address(str(value))
    except ValueError:
        raise ValueError("Enter a valid IPv4 address.") from None
    if not any(address in ipaddress.ip_network(n) for n in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")):
        raise ValueError("Use the private LAN address supplied to host/install.sh.")
    return address


def server_address(server):
    if not re.fullmatch(r"[a-zA-Z_][a-zA-Z0-9_.-]*@[0-9.]+", server):
        raise ValueError("Enter the service account and address as user@private-ipv4.")
    return private_address(server.split("@")[1])


def sector(host, key, ssid, password):
    address = ipaddress.IPv4Address(host)
    ssid, password = ssid.encode(), password.encode()
    if not 1 <= len(ssid) <= 32 or not 8 <= len(password) <= 63 or b"\0" in ssid + password:
        raise ValueError("Expected SSID 1–32 and password 8–63 bytes, without NUL")
    if len(key) != 32:
        raise ValueError("Expected a 32-byte pairing key")
    raw = address.packed + PORT.to_bytes(2, "big") + key + ssid.ljust(33, b"\0") + password.ljust(65, b"\0")
    return (b"KOBRA05!" + raw + hmac.digest(key, raw, "sha256")).ljust(4096, b"\xff")


def images(build, packages):
    boot = build / "bootloader.bin"
    table = build / "partitions.bin"
    app = build / "firmware.bin"
    ota = packages / "framework-arduinoespressif32/tools/partitions/boot_app0.bin"
    tool = packages / "tool-esptoolpy/esptool.py"
    if not tool.is_file() or ota.stat().st_size != 8192 or not 0 < boot.stat().st_size <= 0x7000:
        raise ValueError("Unexpected PlatformIO installation or bootloader")
    data = table.read_bytes()
    if len(data) != 3072 or data[64:80] != bytes.fromhex("aa500010000001000000140061707030"):
        raise ValueError("Expected app0 at 0x10000 with size 0x140000")
    firmware = app.read_bytes()
    if (not 256 < len(firmware) <= CONFIG - APP or firmware[0] != 0xE9
            or firmware[12:14] != b"\x02\x00" or b"KOBRA05!" not in firmware):
        raise ValueError("Incompatible ESP32-S2 image or overlap with pairing sector")
    return tool, [(0x1000, boot), (0x8000, table), (0xE000, ota), (APP, app)]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--server", help="KobraLink host account and address: user@private-ipv4 (SSH)")
    parser.add_argument("--port", help="USB serial port, e.g. COM3 or /dev/ttyACM0")
    parser.add_argument("--check", action="store_true", help="Compile and validate only")
    args = parser.parse_args()
    if not args.check and not (args.server and args.port):
        parser.error("provide --server and --port, or --check")
    fw = ROOT / "firmware"
    subprocess.run([sys.executable, "-m", "platformio", "run", "-d", str(fw)], check=True)
    core = Path(os.getenv("PLATFORMIO_CORE_DIR", Path.home() / ".platformio"))
    build = Path(os.getenv("PLATFORMIO_BUILD_DIR", fw / ".pio/build"))
    tool, parts = images(build / BOARD, core / "packages")
    if args.check:
        print("Build and flash layout OK. No device accessed.")
        return
    try:
        host = server_address(args.server)
    except ValueError as error:
        parser.error(str(error))
    key = subprocess.run(["ssh", "-T", args.server, "cat ~/.local/share/kobralink/host/link.key"],
                         check=True, stdout=subprocess.PIPE).stdout
    payload = sector(host, key, input("Wi-Fi SSID: "), getpass.getpass("Wi-Fi password: "))
    print(f"Target: ESP32-S2 on {args.port}. This replaces its firmware and partition table.")
    if input("Type FLASH to continue: ") != "FLASH":
        raise SystemExit("Flash cancelled. No device was written.")
    with tempfile.TemporaryDirectory() as tmp:
        config = Path(tmp) / "pairing.bin"
        config.write_bytes(payload)
        parts.append((CONFIG, config))
        command = [sys.executable, str(tool), "--chip", "esp32s2", "--port", args.port,
                   "--before", "no_reset", "--after", "hard_reset", "write_flash",
                   "--flash_size", "4MB"]
        for offset, path in parts:
            command += [hex(offset), str(path)]
        subprocess.run(command, check=True)
    print("Release BOOT and press RST.")


if __name__ == "__main__":
    try:
        main()
    except (EOFError, KeyboardInterrupt):
        sys.exit("Interrupted. If writing had started, repeat the flash before using the device.")
    except subprocess.CalledProcessError as exc:
        sys.exit(f"Command failed with exit code {exc.returncode}. Review the output above.")
    except (OSError, ValueError) as exc:
        sys.exit(str(exc))
