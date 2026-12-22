# ESP32-S2 firmware

[Build and pair](../docs/setup.md#2-usb-workstation) · [Adapt another display](../docs/porting.md)

Firmware V1.4 targets the 4 MB LOLIN S2 Mini. The [build environment](platformio.ini) selects the [Kobra Go LCD_2.4_V0.0.4 profile](include/profiles/kobra_go.h). The profile defines the GPIO assignments, orientation and LCD initialization table. Compare it with your existing adapter before use. Keep the display ribbon disconnected from the printer controller when using the S2.

| Software interface | Reference settings |
|---|---|
| Frame | 320 × 240, landscape RGB565 |
| Display | Write-only SPI mode 0, 16 MHz default, 4 MHz recovery when holding the knob at reset |
| Input | Four transitions per detent, active-low button |
| Backlight | Active high, PWM for intermediate brightness |
| Network | 2.4 GHz Wi-Fi, paired display session with the KobraLink service |

[main.cpp](src/main.cpp) initializes the display and input pins. [display.h](include/display.h) drives the LCD. [transport.h](include/transport.h) implements the display link and reconnection logic.

Run `python tools/flash.py --check` from the repository root with the [PlatformIO environment](../docs/setup.md#2-usb-workstation) active. This checks the build without writing to a device. Use the pairing helper for first installation. Host menu changes normally require only a [host update](../docs/setup.md#3-verify-or-update).
