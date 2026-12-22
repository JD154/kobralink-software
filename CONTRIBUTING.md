# Contributing to KobraLink

A [compatibility report](.github/ISSUE_TEMPLATE/display.md) helps even without code. Include the display PCB marking, adapter, viewing direction for any connector and the tests that worked or failed. Share only photos you have permission to publish. Remove network details, logs with personal data, credentials and device identifiers.

For a new panel, follow [Port a display](docs/porting.md). For a printer feature, keep its requirements in the host profile. Preserve both the standard and AFC menus. Use English labels and check that the knob can reach every action and exit without running a command.

Use the [host module map](host/README.md) to find the panel and its tests. The [controls guide](docs/controls.md) describes the expected behavior on the display.

For [interactive setup](kobralink.py) changes, keep all prompts in English. Run `python -m unittest discover -s tests -p test_setup.py -v` on Windows or Linux. These tests use temporary files and simulated system commands.

## Run checks without a printer

Run from the repository root on Linux. The [workflow](.github/workflows/check.yml) lists the system Python dependencies. The [setup guide](docs/setup.md#2-usb-workstation) covers the PlatformIO environment.

```bash
bash -n host/install.sh
for profile in standard afc4; do
  export KOBRALINK_PRINTER="$profile"
  xvfb-run -a /usr/bin/python3 -m unittest discover -s tests -v || exit 1
  xvfb-run -a /usr/bin/python3 tools/preview.py "/tmp/$profile.png" || exit 1
done
python -m platformio --version
python tools/flash.py --check
```

The preview uses synthetic status. GTK tests skip without a display or PyGObject. The firmware check does not write to USB. Record the checks you ran and any untested hardware in your change summary. Include a 320 × 240 screenshot for UI changes.

Keep changes focused. List the origin and license of any third-party material. Check [license status](NOTICE.md) before submitting code or redistributing the project.
