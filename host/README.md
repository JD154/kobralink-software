# KobraLink host

[Install on Linux](../docs/setup.md) · [Use the controls](../docs/controls.md) · [Contribute](../CONTRIBUTING.md)

The host owns the menus. A panel change normally needs only a host update. The S2 receives 320 × 240 image tiles and returns encoder events and link statistics.

## Follow a knob event

1. [bridge.py](bridge.py) launches the private KlipperScreen session. [display_link.py](display_link.py) exchanges frames and input with the display.
2. [navigation.py](navigation.py) reads the cumulative encoder counters, handles the Home gesture and routes input to the active view.
3. [compact_ui.py](compact_ui.py) manages Home, job status, connection settings and AFC lane controls. [printer_profile.py](printer_profile.py) defines the menus and Moonraker subscriptions for each printer profile.
4. [compact_panels.py](compact_panels.py) maps the active KlipperScreen panel to a list of rows. It tracks focus and routes the next turn or press to a feature module.

## Choose a module

| Feature | Implementation | Tests |
|---|---|---|
| Print list, thumbnails and metadata | [print_browser](kobra_ui/print_browser.py) | [Directory events](../tests/test_print_browser.py) |
| Job summary, recent prints and reprint checks | [print_history](kobra_ui/print_history.py) | [History and review](../tests/test_print_browser.py) |
| Current layer and G-code marker fallback | [layers](kobra_ui/layers.py) | [Layer tracking](../tests/test_layers.py) |
| Scrolling filename, elapsed time and AFC changes | [job_display](kobra_ui/job_display.py) | [Printing and paused views](../tests/test_job_display.py) |
| AFC tool mapping before printing | [afc_print](kobra_ui/afc_print.py) | [AFC](../tests/test_afc.py) |
| Heaters and manual fans | [temperature](kobra_ui/temperature.py), [fans](kobra_ui/fans.py) | [Rotary controls](../tests/test_thermal.py) |
| Movement and Z adjustment | [motion](kobra_ui/motion.py), [z_offset](kobra_ui/z_offset.py) | [Homing and saves](../tests/test_z_offset.py) |
| Bed leveling | [bed_screws](kobra_ui/bed_screws.py), [mesh](kobra_ui/mesh.py) | [Bed](../tests/test_bed.py) |
| Macros and favorites | [macros](kobra_ui/macros.py) | [UI](../tests/test_ui.py) |
| WLED lighting | [wled](kobra_ui/wled.py) | [Light controls](../tests/test_wled.py) |

[common](kobra_ui/common.py) provides row types, text sizing, shared rotary editing and motion checks. [widgets](kobra_ui/widgets.py) recognizes the pinned KlipperScreen controls. [dialogs](kobra_ui/dialogs.py) preserves the original responses of prompts. [status](kobra_ui/status.py) covers startup and recovery.

## Change a panel

Keep the feature in a module directly under [kobra_ui](kobra_ui/). Connect its rows, input handler and renderer in the router. Use the selected file or device identity when validating a press. Check current printer state again before sending a command. Add an offline test that covers both confirmation and cancellation.

The installer copies the host entry points and the Python modules in this package. It keeps runtime state in the installed host directory. The pairing key, connection settings and macro favorites belong there and must stay out of Git.

## Preview without a printer

From the repository root, with the [GTK dependencies](../.github/workflows/check.yml) installed, choose a profile and a screen. The renderer uses synthetic data and never connects to Moonraker.

```bash
KOBRALINK_PRINTER=standard xvfb-run -a /usr/bin/python3 tools/preview.py /tmp/home.png
KOBRALINK_PRINTER=afc4 xvfb-run -a /usr/bin/python3 tools/preview.py /tmp/z.png --screen z-offset
```

Available screens are `home`, `z-offset`, `temperature` and `fan`. Run the [checks for both profiles](../CONTRIBUTING.md#run-checks-without-a-printer) before sharing a change.
