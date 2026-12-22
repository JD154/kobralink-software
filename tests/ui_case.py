"""Optional GTK checks for the host. No printer, Moonraker or S2 required."""

import importlib.util
import os
from pathlib import Path
import sys
from unittest import TestCase, skipUnless

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "host"))


@skipUnless(os.getenv("DISPLAY") and importlib.util.find_spec("gi"), "requires GTK + Xvfb")
class UICase(TestCase):
    @classmethod
    def setUpClass(cls):
        import gi

        gi.require_version("Gtk", "3.0")
        gi.require_version("Gdk", "3.0")
        import compact_ui as ui
        from kobra_ui import bed_screws, fans, macros, mesh, print_browser, temperature, z_offset

        cls.ui = ui
        cls.bed_screws, cls.fans, cls.macros, cls.mesh = bed_screws, fans, macros, mesh
        cls.print_browser, cls.temperature, cls.z_offset = print_browser, temperature, z_offset

    def lane_data(self):
        ui = self.ui
        d = {
            "webhooks": {"state": "ready"},
            "print_stats": {"state": "standby"},
            "manual_probe": {"is_active": False},
            "toolhead": {"homed_axes": ""},
            "idle_timeout": {"state": "Ready"},
            "pause_resume": {"is_paused": False},
            "AFC": {"lanes": ui.LANES, "current_state": "Idle", "error_state": False, "bypass_state": False},
        }
        for lane in ui.LANES:
            d["AFC_lane " + lane] = dict(
                name=lane,
                tool_loaded=False,
                prep=True,
                load=True,
                weight=800,
                material="PLA",
                color="#000000",
            )
        return d
