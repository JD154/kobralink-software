# KobraLink

Keep the original **Anycubic Kobra Go** display and rotary knob when you switch to Klipper.

[Guía en español](docs/es.md) · [KobraLink Hardware](https://github.com/JD154/kobralink-hardware) · [Interactive setup](docs/setup.md#interactive-setup) · [Use the knob](docs/controls.md) · [Add a display profile](docs/porting.md)

## TL;DR

KobraLink turns the stock LCD into a wireless KlipperScreen control panel. The display cable plugs into an **ESP32-S2 Mini** adapter. Your printer controller keeps its existing connection to Klipper.

1. **Your Linux host runs KlipperScreen** on a virtual 480 × 360 display. KobraLink lays out compact menus and scales the image to 320 × 240.
2. **The S2 connects to KobraLink** over 2.4 GHz Wi-Fi. The host sends changed areas of the screen. The S2 draws them on the LCD over SPI using the [Kobra Go firmware profile](firmware/include/profiles/kobra_go.h).
3. **The knob controls the menus.** The S2 sends turns and clicks back over the same connection. Turn to highlight an action and press to select it.

Inspired by [DakillerV’s Esp32TFTVNC](https://github.com/DakillerV/Esp32TFTVNC). KobraLink uses its own two-way display protocol, so you don’t need a VNC server.

| Standard printer | Optional four-lane AFC |
|:---:|:---:|
| ![Standard Home](docs/images/standard.png) | ![AFC Home](docs/images/afc.png) |

## How the ESP32 connects

**Pair once over USB.** The host installer creates a pairing key and starts `kobralink.service`. On the computer connected to the S2, [the flashing tool](docs/setup.md#2-usb-workstation) retrieves that key over SSH and saves it on the S2 with your Wi-Fi credentials, the host’s LAN address and TCP port `47652`.

**After pairing, USB only supplies power.** On each boot the S2 joins Wi-Fi, opens a connection to the saved address and authenticates with the pairing key. It retries automatically if the connection drops. The host can use Ethernet or Wi-Fi as long as the S2 can reach it.

```text
Kobra Go LCD + knob
        │ SPI + GPIO
   ESP32-S2 Mini
        │ Wi-Fi · TCP 47652
┌───────┴───────────────────────────┐
│ Linux host · Debian LXC in test   │
│ KobraLink + KlipperScreen         │
│       │ 127.0.0.1:7125            │
│ Moonraker + Klipper               │
└───────┬───────────────────────────┘
        │ USB
   BTT SKR Pico
```

In this [tested setup](#compatibility), the S2 connects to the LXC container’s LAN address. KlipperScreen uses the local Moonraker API, and Klipper handles the USB connection to the printer controller.

## Get started

Building the adapter? [KobraLink Hardware](https://github.com/JD154/kobralink-hardware) has the parts list, printable files and assembly guide. Check the [cable orientation and pinout](https://github.com/JD154/kobralink-hardware/blob/main/wiring/pinout.md) against the [firmware profile](firmware/include/profiles/kobra_go.h) before powering the display.

Extract the same release on your Linux host and USB computer. From the project folder, open [KobraLink Setup](kobralink.py) with `python3 kobralink.py` on Linux or macOS, or `python kobralink.py` on Windows.

```text
KobraLink Setup
------------------------------------------------
1   Install host service
2   Configure printer profile
3   Build or flash ESP32-S2
4   Test connection
5   Update KobraLink host
6   Uninstall host service
0   Exit
```

1. **On the Linux host**, check the [requirements](docs/setup.md#1-linux-host). Run option **1** as the service owner and select Standard or four-lane AFC. Keep the SSH destination shown at the end.
2. **On the USB computer**, check the [firmware profile](firmware/README.md) and [USB instructions](docs/setup.md#2-usb-workstation). Choose **3**, then **2** to pair and flash. Check the S2 port before typing `FLASH`.
3. **On either computer**, use **4** to check the link, then [try the knob](docs/controls.md).

See the [setup guide](docs/setup.md) for maintenance, manual commands and troubleshooting.

## What you can do

- Browse print files with thumbnails and automatic refresh. With AFC, review tool assignments and lane materials before printing.
- Adjust nozzle and bed temperatures, fan speed and Z offset with the knob.
- Inspect bed meshes, review screw adjustments, pin favorite macros and control compatible WLED lights.

## Compatibility

We tested firmware V1.4 and the English interface on **one modified Anycubic Kobra Go**.

| Component | Tested setup |
|---|---|
| Klipper host | Debian in an LXC container on a Proxmox mini PC |
| Printer controller | BTT SKR Pico connected to the host via USB |
| Display | Original Kobra Go `LCD_2.4_V0.0.4` with rotary knob |
| Display adapter | LOLIN S2 Mini V1.0.0 (ESP32-S2) |

The SKR Pico replaced the original Anycubic motherboard. The mini PC ran the host software without a Raspberry Pi.

**Other Linux hosts.** KobraLink uses Moonraker and a network connection to the display. It has no dependency on the SKR Pico, LXC or host GPIO pins. A Raspberry Pi running Raspberry Pi OS (Raspbian) is a potential host if it meets the [service requirements](docs/setup.md#1-linux-host). A clean install on a second host, including a Pi, remains untested.

**Other displays.** The LCD controller ID is unknown. Other LCD revisions, the Kobra Neo, the Kobra 2 Neo and other ESP boards need [separate testing](docs/porting.md).

## Project layout

| Path | Contents |
|---|---|
| [kobralink.py](kobralink.py) | Interactive host and USB setup |
| [firmware](firmware/README.md) | S2 display driver, encoder, network client and board profile |
| [host](host/README.md) | Linux service installer, display bridge, panel modules and printer profiles |
| [docs](docs/README.md) | Setup, controls, compatibility and Spanish instructions |
| [tools](tools/) | USB provisioning and offline previews |
| [tests](tests/) | Offline checks for both profiles |

See [Contributing](CONTRIBUTING.md) for local checks and [project status](NOTICE.md) for attribution and licensing. This independent community project is under review.
