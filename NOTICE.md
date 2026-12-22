# Project status and references

KobraLink is an independent integration for rotary-encoder displays. This source snapshot is prepared for review. A project license has not yet been selected. Before public release, review the origin and applicable terms of the display initialization data, fonts, icons, UI assets and integration code, retain required notices and add the chosen license.

## Runtime and firmware references

- [KlipperScreen](https://github.com/KlipperScreen/KlipperScreen/tree/402d2adbb8315cbab42f1c308be7fe762fe1934f) is fetched separately by the installer at a pinned revision. The bridge uses its internal GTK interfaces. Recheck those interfaces before updating the pin.
- [Moonraker](https://github.com/Arksine/moonraker) and [Klipper](https://github.com/Klipper3d/klipper) run on the printer host. The optional AFC profile targets [AFC-Klipper-Add-On](https://github.com/ArmoredTurtle/AFC-Klipper-Add-On).
- The Kobra Go initialization parameters were based on Anycubic's [Kobra Go LCD initialization](https://github.com/ANYCUBIC-3D/Kobra_Go/blob/master/source/board/bsp_spi_tft.cpp#L395-L484). The driver does not read a panel ID.

## Inspiration

[Esp32TFTVNC by DakillerV](https://github.com/DakillerV/Esp32TFTVNC) inspired the idea of using an ESP32 to display a remote interface on an SPI TFT. That project uses ArduinoVNC. KobraLink uses its own protocol to send image updates to the ESP32-S2 and return knob input to the Linux host.

## Community references

The [Kobra 2 Neo ESP32 VNC experiment](https://redd.it/1e7ab61), [Anycubic Kobra Go / Neo LCD Driver](https://github.com/jokubasver/Anycubic-Kobra-Go-Neo-LCD-Driver) and [KlipperScreen Encoder Driver](https://github.com/SomeSpaceNerd/KlipperScreen-Encoder-Driver) provided useful context. These references do not establish electrical compatibility with other display models.
