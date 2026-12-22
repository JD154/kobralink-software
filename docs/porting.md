# Add a display

First identify the LCD board, its revision and the interface at the connector. Two printers with similar housings may use different controllers or wiring. Record your findings in a [display report](../.github/ISSUE_TEMPLATE/display.md). A useful report can start with an unknown controller.

## Same S2 Mini and compatible 320 × 240 SPI panel

The small port is a new header. This path assumes the same write commands, landscape RGB565 pixels, active-high backlight, active-low button and quadrature knob with four transitions per detent.

1. Copy [kobra_go.h](../firmware/include/profiles/kobra_go.h) into the same directory with a name identifying your board and revision. Leave the reference file intact.
2. Set the SPI, backlight and knob GPIOs. Check the panel supply and signal levels separately. Verify the orientation of both ends of any cable with power removed.
3. Set `kOrientation` and `initTable` from your panel's documentation. Each row holds a command, a byte count and up to 14 parameter bytes. Check the shared reset, sleep, inversion and display-on sequence in [display.h](../firmware/include/display.h). If it differs, implement the new driver behavior separately.
4. For a local trial change only the header filename in [platformio.ini](../firmware/platformio.ini). Keep the same board and flash layout. Run `python tools/flash.py --check`. Follow [setup](setup.md) to pair the dedicated S2. Hold the knob during reset to start at 4 MHz.
5. Test with a non-production setup. Verify the entire image, color order, one highlight per detent in both directions, short click, return home, dimming, wake and reconnect. Do not run print or motion commands to test navigation. Report which tests you performed.

For a contribution keep the reference profile as default. Document how to select yours and include a clearly oriented connector diagram. Mark any unverified wiring as such.

## When a header is insufficient

| Difference | Where to work |
|---|---|
| Different reset, offsets, backlight polarity or encoder decoding | [Display driver](../firmware/include/display.h) and [entry point](../firmware/src/main.cpp) |
| Different MCU or flash layout | [Build environment](../firmware/platformio.ini), SPI implementation and [USB helper](../tools/flash.py) including partition checks |
| Different resolution | [Host capture](../host/bridge.py), [host transport](../host/display_link.py), [S2 transport](../firmware/include/transport.h), display buffers and layout |
| Different printer capabilities | [Printer profiles](../host/printer_profile.py) and the relevant host panels. No screen firmware change is required. |

V1.4 fixes the transmitted image at 320 × 240. The host renders at 480 × 360, scales the image, then sends changed 16 × 8 tiles as RGB565. Adjacent tiles may share a transfer. Never change just the dimensions in the header or remove the compile-time assertion. A new geometry needs coordinated changes and tests on both ends. UART smart displays and touch input are outside this implementation.
