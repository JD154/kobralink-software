# Install KobraLink

Use the same source revision on the Linux host and USB workstation. Run commands from the repository root. The firmware targets a dedicated 4 MB LOLIN S2 Mini. Use a trusted private LAN and keep the display port and Moonraker off the public internet.

This is a new installation path. If an older display service already listens on TCP 47652, keep that service intact and test on a separate host or stop it deliberately during migration. An existing device needs the matching key. The new installation creates its own.

## Interactive setup

Run `python3 kobralink.py` on Linux or macOS, or `python kobralink.py` on Windows. The menu uses the Python standard library. USB builds use Python 3.11–3.13. Run host actions as the Linux service owner without sudo. From another computer you can sign in to the Linux host over SSH and run the menu there.

| Option | Where | What happens |
|---|---|---|
| **1 · Install host service** | Linux host | Check the LAN address, select a profile, optionally install packages via APT and enable startup without login. Confirm to install and start the service. |
| **2 · Configure printer profile** | Linux host | Change between Standard and AFC. The service restarts with its existing address and key. If startup fails, setup restores the old profile and requests a restart. |
| **3 · Build or flash ESP32-S2** | USB computer | Choose **1** to compile and check the flash layout without connecting a board. Choose **2** to pair and flash. |
| **4 · Test connection** | Either | Check local Moonraker access, service state and the first frame acknowledgement. Windows and macOS use SSH. Linux can check locally or over SSH. |
| **5 · Update KobraLink host** | Linux host | Run this from a newly extracted release. Reinstall the host from that folder using the saved IP, profile, key, favorites and KlipperScreen configuration. Firmware stays unchanged. |
| **6 · Uninstall host service** | Linux host | Type `UNINSTALL` to disable the service and move its files and unit into a private `~/.local/share/kobralink-backup-*` folder. |

**First installation.** Use **1** on the host, then **3 → 2** on the USB computer and **4** to verify. At menu prompts, Enter accepts a displayed default and `0` goes back. On APT systems, review the package list before confirming. Enabling lingering affects all user services for that Linux account.

**USB setup.** The menu looks for PlatformIO 6.2.0 and offers to install it in `.kobralink-venv` if needed. Have the SSH account, LAN address and Wi-Fi credentials ready. Disconnect any external 5 V supply before connecting the S2 by USB. Follow the BOOT and RST prompts. Check the listed device description or rescan with `R`. Flashing overwrites the S2 firmware and partition table. Never select the printer controller. Type `FLASH` only after checking the port.

**Connection check.** Use the same Linux account as for installation. The check reads service state and bridge markers without taking the display connection. A frame acknowledgement means the S2 replied during the current session. Verify the physical image and knob separately. A display can be connected while Klipper is shut down.

**Maintenance.** Wait until the printer is idle. If Moonraker cannot report job state, check it yourself before confirming. Uninstall keeps Klipper, Moonraker, system packages, account lingering and the S2 unchanged. Protect the backup because it contains the pairing key. Reinstalling from scratch generates a new key and requires pairing again.

The manual steps below are an alternative to the menu. Use the same service account and source version for either method.

## 1. Linux host

Install KobraLink on the host running Moonraker. The supplied configuration expects local API access at `127.0.0.1:7125`. The installer uses Bash, Python 3 with a virtual environment, GTK 3, Xvfb, D-Bus and a working `systemd --user` session. No physical monitor or host GPIO pins are needed.

The commands below use APT and [Debian package names](../host/debian-packages.txt). On Raspberry Pi OS (Raspbian) or another Linux distribution, check the package names and availability for your release and CPU architecture. On systems without APT, install equivalent dependencies with your package manager. The [tested setup](../README.md#compatibility) used Debian in LXC.

### Choose the service address

- Use a stable private IPv4 address assigned to the host running `kobralink.service`. A DHCP reservation works. In a bridged LXC setup, use the container’s LAN address. On a Raspberry Pi, use the Pi’s Ethernet or Wi-Fi address.
- The S2 joins a 2.4 GHz Wi-Fi network and initiates the connection to this address on TCP `47652`. Allow traffic from the S2 to that port. The host may be wired. Keep `127.0.0.1:7125` for local Moonraker access only.
- Use the same IP for the installer and the USB helper’s `--server` option. The S2 stores that address during pairing and retries automatically after a disconnect.

### Install the service

As the normal user who will run the display, install the dependencies and choose **one** profile. Replace the example IP with the host's private LAN address.

```bash
sudo apt-get update
sudo apt-get install -y $(cat host/debian-packages.txt)
bash host/install.sh 192.168.1.50 standard
```

| Profile | Use when |
|---|---|
| `standard` | Single extruder and heated bed. Home includes Extrude. Printing uses native KlipperScreen controls. No AFC tool mapping. |
| `afc4` | AFC is installed with physical `lane1` through `lane4`, mapped to T0 through T3. Requires the host to read the local G-code directory. Adds lane status, colors, mapping and change counts. |

For AFC use `bash host/install.sh 192.168.1.50 afc4`. Check the macros and tool assignments on your printer first. AFC operations use commands such as `SET_MAP`, `SET_COLOR`, `TOOL_LOAD`, `TOOL_UNLOAD` and `CHANGE_TOOL`. Saved mappings persist after a print. This profile retains the original surface-offset checks for klipper-macros. Standard Z adjustment requires homed axes, valid printer state and an inactive manual probe. A confirmed adjustment can move the nozzle immediately. Verify your printer's offset conventions and any custom overrides.

For daily operation, see [AFC material and lane controls](controls.md#afc).

The installer creates `~/.local/share/kobralink`, checks out KlipperScreen at the revision in `host/install.sh`, creates a venv and registers `kobralink.service` with user systemd. To run it after reboot without logging in, enable lingering for this account once.

```bash
sudo loginctl enable-linger "$USER"
systemctl --user status kobralink.service
```

The service accepts one paired display at a time. The USB workstation needs SSH access to the host to retrieve the pairing key. During normal use the S2 talks directly to the service over TCP.

## 2. USB workstation

Disconnect any external 5 V input before attaching the S2 USB cable.

Use Python 3.11–3.13 and an OpenSSH client. Verify the SSH host fingerprint before pairing. The first build downloads the PlatformIO toolchain. **Flashing replaces the bootloader, partition table and application.** Back up any previous firmware you need. Do not select the printer controller's USB port.

```bash
python -m venv .venv
# Linux / macOS
source .venv/bin/activate
# Windows PowerShell instead
# .\.venv\Scripts\Activate.ps1
python -m pip install platformio==6.2.0
python tools/flash.py --check
```

The check only compiles and validates the layout. Hold **0 / BOOT**, press and release **RST**, then release **0**. Find the S2's bootloader port on your computer. Use the same host account and address as above.

```bash
python tools/flash.py --server user@192.168.1.50 --port COM3
```

On Linux use your device path in place of `COM3`, for example `/dev/ttyACM0`. Here `--port` selects the USB serial device. The helper retrieves the host’s pairing key via SSH and prompts for your Wi-Fi SSID and password. Confirm the USB port before typing `FLASH`. The helper writes the network settings, service address, TCP port and key to the S2 in a separate configuration sector. After pairing you can disconnect the workstation and power the S2 from a USB charger.

The device stores the Wi-Fi password and pairing key in readable flash. Protect the module and erase its flash before giving it away. Keep the host's `link.key` private. The host and S2 use this shared key to authenticate the display session. A key or address change requires pairing again.

## 3. Verify or update

After reset, expect **STARTING DISPLAY**, **CONNECTING TO WI-FI**, **CONNECTING TO SERVER**, then Home or the Klipper status page. Rotate one detent and confirm that focus changes once. Try opening Macros and returning without executing a command.

```bash
journalctl --user -u kobralink.service -n 40 --no-pager
```

- **CONFIG MISSING** means the S2 did not accept the pairing sector. Pair with the helper. A plain PlatformIO upload does not create this sector.
- **SERVER UNREACHABLE** means the display could not reach the configured listener. Run `systemctl --user status kobralink.service` on the Linux host and check that `ss -ltn 'sport = :47652'` shows the address used for pairing. Check the firewall and whether Wi-Fi clients can reach that address. If the host IP changed, restore the previous address or rerun the installer and pair again with the new address.
- **Blank or corrupted image** warrants checking the cable orientation and profile. Holding the knob while resetting restores 4 MHz. The default saved clock is 16 MHz. Try 40 MHz through Connection only after the image is stable.
- **No Home menu** can also mean Klipper is not ready. Check Moonraker and the printer separately.

For host-only updates, rerun the installer with the same address and profile when idle. It preserves the key, favorites and KlipperScreen configuration. To disable the display, run `systemctl --user disable --now kobralink.service`. Files and preferences remain on disk.

Continue to [the controls guide](controls.md) or return to [the documentation index](README.md).
