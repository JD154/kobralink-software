"""Simulate WLED locally without opening any sockets."""
from dataclasses import replace
from pathlib import Path
import sys
from types import SimpleNamespace
from unittest import TestCase, mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "host"))
from kobra_ui import wled as w


class LightsTests(TestCase):
    def setUp(self):
        self.zone = w.Zone(1, "Printhead", 11, 16, True, 255, "FFE0A0", 0)
        self.state = w.State(True, 50, 1, (self.zone,))
        self.panel = w.Lights(SimpleNamespace(PALETTE=(), BACK=-1, GLib=mock.Mock()))
        self.panel.state = self.state
        self.panel.presets = {1: "Default", 2: "Off", 5: "Heating"}

    def test_discovery(self):
        cfg = {"wled leds": {"address": "192.168.1.50", "port": 80}}
        with mock.patch.object(w, "request", return_value={"result": {"config": cfg}}):
            self.assertEqual(w.discover(), ("192.168.1.50", 80))
            cfg["wled leds"]["address"] = "127.0.0.1"
            with self.assertRaises(w.NotConfigured):
                w.discover()
            cfg.clear()
            with self.assertRaises(w.NotConfigured):
                w.discover()

    def test_level_and_scope(self):
        for level in range(1, 101):
            command = w.payload(None, "brightness", level)
            self.assertEqual(w.percent(command["bri"]), level)
            self.assertEqual(w.payload(1, "brightness", level), {"seg": [{"id": 1, **command}]})
        self.assertEqual(w.payload(None, "power", False), {"on": False})
        self.assertEqual(w.payload(0, "power", True), {"seg": [{"id": 0, "on": True}]})
        self.assertEqual(w.payload(None, "preset", 6), {"ps": 6})
        solid = w.payload(1, "color", "FFE0A0")["seg"][0]
        self.assertEqual((solid["id"], solid["fx"], solid["col"]), (1, 0, [[255,224,160,0]]))
        for value in (0, 101):
            with self.assertRaises(ValueError):
                w.payload(None, "brightness", value)

    def test_preset_race_and_readback(self):
        changed = replace(self.state, preset=5, zones=())
        addr = ("test", 80)
        with mock.patch.object(w, "request") as http, mock.patch.object(w, "read_state") as read, \
             mock.patch.object(w.time, "sleep"):
            read.return_value = changed
            self.assertEqual(w.apply(addr, self.state, 1, "brightness", 50)[0], changed)
            http.assert_not_called()
            read.side_effect = [self.state, replace(self.state, zones=(replace(self.zone, bri=128),))]
            self.assertEqual(w.apply(addr, self.state, 1, "brightness", 50)[1], "Applied")
            http.assert_called_once_with(addr, "/json/state", {"seg": [{"id":1, "bri":128}]})
            read.side_effect = [self.state] * 3
            self.assertIn("Not verified", w.apply(addr, self.state, None, "brightness", 65)[1])

    def test_zone_edit_and_power(self):
        view = mock.Mock(page="Lights zone")
        self.panel.zone_id = 1
        with mock.patch.object(self.panel, "refresh") as send:
            self.panel.activate(view, "Brightness")
            send.assert_not_called()
            view.page = "Lights brightness"
            self.panel.turn_level(self.panel.levels.index(100), -10)
            send.assert_called_once_with((self.state, 1, "live", 128))
            self.panel.busy = self.panel.writing = True
            self.panel.activate(view, 50)
            view.pop.assert_called_once()
            self.panel.complete(None, {}, replace(self.state, zones=(replace(self.zone, bri=128),)),
                                "", "", True)
            self.assertIsNone(self.panel.live)
            send.assert_called_once()
            view.page = "Lights"
            self.panel.zone_id = None
            self.panel.presets = {1: "Default", 2: "Off"}
            self.panel.state = replace(self.state, on=False, preset=2)
            self.panel.activate(view, "Power")
            send.assert_called_with((self.panel.state, None, "preset", 1))

    def test_live_response_and_external_changes(self):
        before = self.state
        addr = ("test", 80)
        for zone in (None, 1):
            after = replace(before, preset=-1, bri=128) if zone is None else replace(
                before, preset=-1, zones=(replace(self.zone, bri=128),))
            with mock.patch.object(w, "read_state", return_value=before), \
                 mock.patch.object(w, "request", return_value={"seg": []}) as post, \
                 mock.patch.object(w, "parse_state", return_value=after):
                self.assertEqual(w.apply(addr, before, zone, "live", 128), (after, ""))
                post.assert_called_once_with(addr, "/json/state",
                    dict(w.payload(zone, "brightness", 50), tt=0, v=True))
                self.assertIn("changed", w.apply(addr, after, zone, "live", 100)[1])
                post.assert_called_once()

    def test_quick_turn_and_restore(self):
        p = self.panel
        p.activate(mock.Mock(page="Lights"), "Brightness")
        with mock.patch.object(p, "refresh") as send, mock.patch.object(w.time, "monotonic", return_value=1):
            i = p.turn_level(p.levels.index(20), 1)
            send.assert_called_once_with((self.state, None, "live", 64))
            p.busy = True
            for step in (1, 2, -1, 3):
                i = p.turn_level(i, step)
            self.assertEqual(p.levels[i], 50)
            send.assert_called_once()
            state = replace(self.state, bri=64)
            p.complete(None, {}, state, "", "", True)
            send.assert_called_once()
            delay, flush = p.ui.GLib.timeout_add.call_args.args
            self.assertLessEqual(delay, 86)
            with mock.patch.object(w.time, "monotonic", return_value=2):
                flush()
            send.assert_called_with((state, None, "live", 128))
            p.busy = True
            p.finish_level(cancel=True)
            state = replace(self.state, bri=128)
            with mock.patch.object(w.time, "monotonic", return_value=3):
                p.complete(None, {}, state, "", "", True)
            send.assert_called_with((state, None, "live", 50))
            p.complete(None, {}, self.state, "", "", True)
            self.assertIsNone(p.live)
            self.assertEqual(send.call_count, 3)

    def test_no_wrap_or_stale_write(self):
        p = self.panel
        p.activate(mock.Mock(page="Lights"), "Brightness")
        p.busy = True
        with mock.patch.object(p, "refresh") as send:
            last = len(p.levels) - 1
            self.assertEqual(p.turn_level(3, 70), last)
            self.assertEqual(p.turn_level(last, 5), -1)
            self.assertEqual(p.turn_level(-1, 1), -1)
            self.assertEqual(p.turn_level(-1, -1), last)
            self.assertEqual(p.turn_level(last, -70), 0)
            self.assertEqual(p.turn_level(0, -2), -1)
            p.complete(None, {}, replace(self.state, preset=5), "", "")
            self.assertIsNone(p.live)
            send.assert_not_called()
