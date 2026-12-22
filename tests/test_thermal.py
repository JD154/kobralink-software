from unittest import mock

from ui_case import UICase


class ThermalTests(UICase):
    def test_fan_dial(self):
        sm = self.fans
        data = self.lane_data()
        panel = mock.Mock(
            _kb_fan_note=("", 0),
            devices={
                "fan": dict(changeable=True, scale=mock.Mock()),
                "heater_fan hotend_fan": dict(changeable=False),
                "controller_fan board": dict(changeable=False),
            },
        )
        panel._printer.get_stat.return_value = {"speed": 0.2}
        panel._printer.get_fan_speed.return_value = 0.4
        rows = sm.fan_rows(panel)
        self.assertEqual([r.name for r in rows], ["Part Fan", "Off", "Max"])
        self.assertEqual(sm.draw_fans(panel, rows, 0).count("Auto"), 2)
        self.assertIsNone(sm.fan_guard(panel, data, "heater_fan hotend_fan"))
        self.assertIsNone(sm.fan_guard(panel, data, "controller_fan board"))
        guard = sm.fan_guard(panel, data, "fan")
        for row, initial in zip(rows, (40, 0, 100)):
            editor = sm.FanEditor(row, guard)
            self.assertEqual(editor.draft, initial)
            editor.input(200, False)
            self.assertEqual(editor.draft, 100)
            editor.input(-200, False)
            self.assertIn("Press to turn off", editor.draw(data))
            editor.input(40, False)
            self.assertEqual(editor.input(0, True), "cancel")
            editor.expires = 0
            self.assertEqual(editor.input(1, False), "cancel")
        panel.update_fan_speed.assert_not_called()

    def test_fan_dispatch(self):
        sm = self.fans
        device = "fan_generic aux"
        data = self.lane_data()
        data["print_stats"]["state"] = "printing"
        data[device] = {"speed": 0.5}
        panel = mock.Mock(devices={k: dict(changeable=True, scale=mock.Mock()) for k in ("fan", device)})
        panel._printer.get_stat.return_value = {"speed": 0.5}
        panel._printer.get_fan_speed.return_value = 0.5
        win = mock.Mock(
            _cur_panels=["job_status", "fan"],
            panels={"fan": panel},
            keyboard=None,
            dialogs=[],
            popup_message=None,
        )
        row = sm.fan_rows(panel)[1]
        row.target.has_grab.return_value = False
        editor = sm.FanEditor(row, sm.fan_guard(panel, data, device))
        editor.input(1, False)
        self.assertEqual(editor.input(0, True), "apply")
        with (
            mock.patch.object(sm, "get_data", return_value=data) as fetch,
            mock.patch.object(sm.GLib, "timeout_add") as timer,
        ):
            data["print_stats"]["state"] = "paused"
            editor.apply(win, panel, row, None)
            data["print_stats"]["state"] = "printing"
            data[device]["speed"] = 0.8
            editor.apply(win, panel, row, None)
            panel.update_fan_speed.assert_not_called()
            data[device]["speed"] = 0.5
            editor.apply(win, panel, row, None)
            editor.apply(win, panel, row, None)
            fetch.assert_called_with(device)
            panel.update_fan_speed.assert_called_once_with(row.target, device, 0.51)
            check = timer.call_args.args[1]
            self.assertTrue(check())
            panel._printer.get_fan_speed.return_value = 0.51
            self.assertFalse(check())
            self.assertFalse(panel._kb_fan_pending)

    def test_temperature_edit(self):
        sm = self.temperature
        for name, device, maximum, target in (
            ("Nozzle", "extruder", 300, 210),
            ("Bed", "heater_bed", 130, 60),
        ):
            row = sm.Row(name, "heat_target", mock.Mock(), device)
            data = self.lane_data()
            data[device] = dict(temperature=30, target=target)
            edit = sm.HeatEditor(row, data, (1, maximum))
            self.assertEqual(edit.draft, target)
            self.assertEqual(edit.input(0, True), "cancel")
            self.assertIsNone(edit.input(1, False))
            self.assertEqual(edit.draft, target + 1)
            self.assertIn("Press to apply", edit.draw(data))
            self.assertEqual(edit.input(0, True), "apply")
            self.assertEqual(data[device]["target"], target)
            self.assertIsNone(edit.input(-1, False))
            self.assertEqual(edit.input(0, True), "cancel")
            edit.input(-500, False)
            self.assertEqual(edit.draft, 0)
            self.assertEqual(edit.input(0, True), "apply")
            edit.input(500, False)
            self.assertEqual(edit.draft, maximum)
            edit.input(1, False)
            self.assertEqual(edit.draft, maximum)

    def test_temperature_rotary_speed(self):
        sm = self.temperature
        for device, maximum, expected in (("extruder", 300, 28), ("heater_bed", 130, 23)):
            data = self.lane_data()
            data[device] = dict(target=0, temperature=30)
            with mock.patch.object(sm.time, "monotonic", return_value=100.0) as now:
                edit = sm.HeatEditor(sm.Row("Heat", "heat_target", None, device), data, (1, maximum))
                for _ in range(7):
                    now.return_value += 0.09
                    self.assertIsNone(edit.input(1, False))
                self.assertEqual(edit.draft, expected)
                now.return_value += 0.25
                edit.input(1, False)
                self.assertEqual(edit.draft, expected + 1)
                for _ in range(4):
                    now.return_value += 0.09
                    edit.input(1, False)
                value = edit.draft
                edit.input(-1, False)
                self.assertEqual(edit.draft, value - 1)
                now.return_value += 61
                self.assertEqual(edit.input(0, True), "cancel")

    def test_temperature_minimum(self):
        sm = self.temperature
        data = self.lane_data()
        data["heater_bed"] = dict(target=0, temperature=30)
        edit = sm.HeatEditor(sm.Row("Bed", "heat_target", None, "heater_bed"), data, (15, 130))
        edit.input(1, False)
        self.assertEqual(edit.draft, 15)
        edit.input(-1, False)
        self.assertEqual(edit.draft, 0)

    def test_temperature_dispatch(self):
        sm = self.temperature
        data = self.lane_data()
        data["print_stats"]["state"] = "printing"
        data["extruder"] = dict(target=205, temperature=200)
        data["heater_bed"] = dict(target=60, temperature=60)
        panel = mock.Mock(devices={k: dict(temp=mock.Mock()) for k in ("extruder", "heater_bed")})
        panel._printer.get_config_section.return_value = {"max_temp": 300}
        panel._printer.get_heater_tool_number.return_value = 0
        win = mock.Mock(
            _cur_panels=["job_status", "temperature"],
            panels={"temperature": panel},
            keyboard=None,
            dialogs=[],
            popup_message=None,
        )
        source = mock.Mock()
        source.read.return_value = data
        api = win._ws.api
        with (
            mock.patch.object(sm, "get_data", return_value=data),
            mock.patch.object(sm.GLib, "timeout_add_seconds"),
            mock.patch.object(sm.GLib, "timeout_add") as timer,
        ):
            for name, device in (("Nozzle", "extruder"), ("Bed", "heater_bed")):
                row = sm.Row(name, "heat_target", panel.devices[device]["temp"], device)
                e = sm.HeatEditor(row, data, (1, 300))
                e.input(5 if name == "Nozzle" else -60, False)
                data[device]["target"] += 1
                calls = len(api.mock_calls)
                e.apply(win, panel, row, source)
                self.assertEqual(calls, len(api.mock_calls))
                data[device]["target"] -= 1
                e.apply(win, panel, row, source)
                e.apply(win, panel, row, source)
            api.set_tool_temp.assert_called_once_with(0, 210, mock.ANY)
            api.set_bed_temp.assert_called_once_with(0, mock.ANY)
            api.set_tool_temp.call_args.args[-1]({"result": "ok"})
            poll = timer.call_args.args[1]
            self.assertTrue(poll())
            data["extruder"]["target"] = 210
            self.assertFalse(poll())
            api.set_bed_temp.call_args.args[-1]({"error": {}})
            self.assertFalse(panel._kb_heat_pending)
