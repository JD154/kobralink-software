"""Render a compact KobraLink screen from synthetic data, without a printer."""

import argparse
import sys
from pathlib import Path

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("GdkPixbuf", "2.0")
from gi.repository import GdkPixbuf, Gtk

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "host"))
import compact_ui as ui
from kobra_ui.common import Row
from kobra_ui.fans import FanEditor
from kobra_ui.temperature import HeatEditor
from kobra_ui.z_offset import Offset


def render(view, screen):
    data = {
        "webhooks": {"state": "ready"},
        "print_stats": {"state": "standby"},
        "heater_bed": {"temperature": 28},
        "extruder": {"temperature": 29},
        "toolhead": {"homed_axes": "xyz"},
        "gcode_move": {"homing_origin": [0, 0, -0.015]},
        "manual_probe": {"is_active": False},
    }
    if ui.AFC:
        data["AFC"] = {"current_state": "Idle", "error_state": False}
        sheet = {"active": "PEI", "available": {"PEI": {"offset": -0.015}}}
        data["save_variables"] = {"variables": {"bed_surfaces": sheet}}
        data["gcode_macro _km_save_state"] = {"is_ephemeral": 0}

    if screen == "z-offset":
        panel = Offset()
        panel.enter(data)
        return panel.draw(data)
    if screen == "temperature":
        data["extruder"].update(temperature=198.5, target=200)
        data["heater_bed"].update(temperature=59.8, target=60)
        editor = HeatEditor(Row("Nozzle", "heat_target", None, "extruder"), data, (1, 275))
        editor.input(10, False)
        return editor.draw(data)
    if screen == "fan":
        editor = FanEditor(Row("Part Fan", "fan_speed", None, "fan"), (40, "standby", None, 0.4))
        editor.input(25, False)
        return editor.draw(data)
    return ui.render("Home", data, ui.HOME, 0, None, view.lane, "", "")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", help="Destination PNG file")
    parser.add_argument("--screen", choices=("home", "z-offset", "temperature", "fan"), default="home")
    args = parser.parse_args()
    view = ui.ListView(status=object())
    view.draw(Gtk.Window(), render(view, args.screen))
    image = view.image.get_pixbuf().scale_simple(320, 240, GdkPixbuf.InterpType.BILINEAR)
    image.savev(args.output, "png", [], [])


if __name__ == "__main__":
    main()
