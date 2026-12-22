from unittest import mock

from ui_case import UICase


class ZOffsetTests(UICase):
    def test_motion_guards(self):
        d = {
            "webhooks": {"state": "ready"},
            "toolhead": {"homed_axes": "xyz"},
            "manual_probe": {"is_active": False},
            "print_stats": {"state": "standby"},
            "gcode_move": {"homing_origin": [0, 0, 0]},
        }
        self.assertEqual(bool(self.z_offset.zcontext(d)[-1]), self.ui.AFC)
        d["toolhead"]["homed_axes"] = "xy"
        self.assertTrue(self.z_offset.zcontext(d)[-1])
        d["print_stats"]["state"] = "printing"
        self.assertTrue(self.z_offset.motion_block(d))

    def z_data(self):
        d = self.lane_data()
        d.update(
            virtual_sdcard={"is_active": False},
            extruder={"target": 0},
            heater_bed={"target": 0},
            gcode_move={"homing_origin": [0, 0, 0.020]},
            gcode={"commands": ["Z_OFFSET_APPLY_PROBE", "SAVE_VARIABLE", "SAVE_CONFIG"]},
        )
        settings = {
            "probe": {"z_offset": 1.85},
            "stepper_z": {"endstop_pin": "probe:z_virtual_endstop"},
            "gcode_macro set_gcode_offset": {"rename_existing": "_KM_SET_GCODE_OFFSET_BASE"},
            "gcode_macro _init_surfaces": {},
        }
        d["configfile"] = dict(settings=settings, save_config_pending=False, save_config_pending_items={})
        d["gcode_macro _km_save_state"] = {"is_ephemeral": 0}
        d["save_variables"] = {
            "variables": {
                "bed_surfaces": {
                    "active": "test",
                    "available": {"test": {"offset": 0.02}},
                    "probe_z": 1.925,
                    "endstop_z": 0.0,
                }
            }
        }
        return d

    def test_offset_home_and_return(self):
        sm, d = self.z_offset, self.z_data()
        win = mock.Mock(keyboard=None, dialogs=[], popup_message=None)
        send = win._ws.api.gcode_script
        z = sm.Offset()
        z.enter(d)
        self.assertTrue(z.home_focus)
        self.assertIn("Home All", z.draw(d))
        with mock.patch.object(sm, "get_data", return_value=d):

            def tap():
                z.apply(win, d, lambda: True)

            tap()
            tap()
            send.assert_not_called()
            tap()
            z.move(1)
            d["virtual_sdcard"]["is_active"] = True
            tap()
            send.assert_not_called()
            d["virtual_sdcard"]["is_active"] = False
            tap()
            z.move(1)
            tap()
            tap()
            send.assert_called_once_with("G28", mock.ANY)
            send.call_args.args[1]({"result": "ok"})
            d["toolhead"]["homed_axes"] = "xy"
            z.observe(d)
            self.assertTrue(z.homing)
            d["toolhead"]["homed_axes"] = "xyz"
            z.observe(d)
            self.assertFalse(z.homing or z.home_focus)
            self.assertEqual(sm.STEPS[z.i], -5)
            self.assertIn("Proposed", z.draw(d))
            z.move(5)
            self.assertTrue(z.saving)
            z.move(1)
            self.assertTrue(z.home_focus)
            self.assertEqual(send.call_count, 1)

    def test_offset_busy(self):
        sm = self.z_offset
        for key, value in (
            ("print_stats", {"state": "printing"}),
            ("print_stats", {"state": "paused"}),
            ("manual_probe", {"is_active": True}),
            ("AFC", {"current_state": "Loading"}),
            ("webhooks", {"state": "shutdown"}),
        ):
            d = self.z_data()
            d[key] = value
            with self.assertRaises(ValueError):
                sm.ZSave.read(d)
            z = sm.Offset()
            z.enter(d)
            z.apply(mock.Mock(), d, lambda: True)
            self.assertFalse(z.home_review)

    def test_offset_save_sheet(self):
        import ast

        sm, d = self.z_offset, self.z_data()
        plan = sm.ZSave.read(d)
        self.assertEqual(plan.after, 1.830)
        store, commit = plan.script().splitlines()
        sheet = ast.literal_eval(store.split('VALUE="')[1][:-1])
        self.assertEqual(sheet["probe_z"], plan.after)
        self.assertEqual(sheet["available"], {"test": {"offset": 0}})
        self.assertEqual(commit, "SAVE_CONFIG")
        d["save_variables"]["variables"]["bed_surfaces"]["available"]["second"] = {"offset": 0.1}
        with self.assertRaises(ValueError):
            sm.ZSave.read(d)

    def test_offset_save_confirmation(self):
        sm = self.z_offset
        for expected in (True, False):
            d = self.z_data()
            panel = mock.Mock(defer_save_config_prompt=False)
            win = mock.Mock(
                keyboard=None, dialogs=[], popup_message=None, _cur_panels=["move"], panels={"move": panel}
            )
            send = win._ws.api.gcode_script
            z = sm.Offset()
            z.enter(d)
            z.move(1)
            self.assertTrue(z.saving)
            with (
                mock.patch.object(sm, "get_data", return_value=d),
                mock.patch.object(sm.GLib, "timeout_add_seconds"),
            ):

                def tap():
                    z.apply(win, d, lambda: True)

                tap()
                self.assertFalse(z.yes)
                tap()
                self.assertFalse(z.plan)
                tap()
                z.move(1)
                z.review_until = 0
                tap()
                send.assert_not_called()
                tap()
                z.move(1)
                plan = z.plan
                tap()
                send.assert_called_once_with("Z_OFFSET_APPLY_PROBE", mock.ANY)
                d["configfile"].update(
                    save_config_pending=True,
                    save_config_pending_items={"probe": {"z_offset": "1.830" if expected else "1.825"}},
                )
                ack = send.call_args.args[1]
                ack({"result": "ok"})
                ack({"result": "ok"})
                if expected:
                    self.assertEqual(send.call_count, 2)
                    self.assertEqual(send.call_args.args[0], plan.script())
                else:
                    self.assertEqual(send.call_count, 1)
                    self.assertFalse(panel.defer_save_config_prompt)

    def test_offset_standard(self):
        sm, d = self.z_offset, self.z_data()
        del d["gcode_macro _km_save_state"], d["save_variables"]
        d["configfile"]["settings"] = {
            "stepper_z": {"endstop_pin": "^PA0", "position_endstop": 1.0, "position_max": 245}
        }
        d["gcode"]["commands"].append("Z_OFFSET_APPLY_ENDSTOP")
        with mock.patch.object(sm, "AFC", False):
            plan = sm.ZSave.read(d)
            self.assertEqual(plan.command, "Z_OFFSET_APPLY_ENDSTOP")
            self.assertEqual(plan.after, 0.98)
            self.assertEqual(plan.script(), "SAVE_CONFIG")
