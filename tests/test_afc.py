from unittest import mock

from ui_case import UICase


class AFCTests(UICase):
    def test_home_before_afc_actions(self):
        for action, current in (("Load", None), ("Unload", "lane1"), ("Change", "lane2")):
            with self.subTest(action=action):
                self.check_afc_home(action, current)

    def check_afc_home(self, action, current):
        ui = self.ui
        d = self.lane_data()
        if not ui.AFC:
            self.assertIsNone(ui.action_needing_home(d, "lane1"))
            return
        d["AFC"]["current_load"] = current
        if current:
            ui.channel(d, current)["tool_loaded"] = True
        d["AFC"]["units"] = ["HTLF HTLF_1"]
        x = ui.channel(d, "lane1")
        x.update(unit="HTLF_1", loaded_to_hub=True)
        self.assertIn("At hub +", ui.channel_view(d, "lane1", "", ("Back",), 0))
        x["load"] = False
        self.assertNotIn("At hub", ui.channel_view(d, "lane1", "", ("Back",), 0))
        self.assertIsNone(ui.action_needing_home(d, "lane1"))
        x["load"] = True
        for axes in ("", "xy", "z"):
            d["toolhead"]["homed_axes"] = axes
            self.assertEqual(ui.action_needing_home(d, "lane1"), action)
            self.assertEqual(list(ui.operations(d, "lane1")[0]), [] if action == "Unload" else ["Eject"])
        win = mock.Mock(_cur_panels=["main_menu"], dialogs=[], popup_message=None, keyboard=None)
        view = ui.ListView(status=mock.Mock())
        view.source.read.return_value = d

        def prompt():
            view.home("Lane")
            view.identity = object()
            view.index = view.data(d, None)[0].index(action)
            view.activate(win, None, d, None, action)
            self.assertEqual((view.page, view.index, view.op), ("Home for AFC", 0, action))

        prompt()
        view.activate(win, None, d, None, "Back")
        self.assertEqual(view.page, "Lane")
        api = win._ws.api.gcode_script
        with (
            mock.patch.object(ui, "get_data", return_value=d),
            mock.patch.object(ui.GLib, "timeout_add_seconds") as timers,
            mock.patch.object(ui.GLib, "timeout_add") as poll,
            mock.patch.object(ui.GLib, "idle_add", side_effect=lambda f, arg: f(arg)),
            mock.patch.object(
                ui.threading, "Thread", side_effect=lambda target, daemon: mock.Mock(start=target)
            ),
        ):
            for obj, key, val in (
                ("manual_probe", "is_active", True),
                ("print_stats", "state", "printing"),
                ("AFC", "error_state", True),
                ("AFC_lane lane1", "load", False),
                ("toolhead", "homed_axes", "xyz"),
                ("pause_resume", "is_paused", True),
            ):
                prompt()
                with mock.patch.dict(d[obj], {key: val}):
                    view.activate(win, None, d, None, "Home All")
                self.assertFalse(view.busy)
            prompt()
            with (
                mock.patch.dict(d["AFC"], current_load="lane3"),
                mock.patch.dict(ui.channel(d, current or "lane1"), tool_loaded=False),
                mock.patch.dict(ui.channel(d, "lane3"), tool_loaded=True),
            ):
                view.activate(win, None, d, None, "Home All")
            self.assertFalse(view.busy)
            api.assert_not_called()
            prompt()
            view.activate(win, None, d, None, "Home All")
            api.call_args.args[1]({"error": "failed"})
            self.assertFalse(view.busy)
            self.assertIn("failed", view.edit_note)
            poll.assert_not_called()
            prompt()
            view.activate(win, None, d, None, "Home All")
            _, expire, note = timers.call_args.args
            expire(note)
            api.call_args.args[1]({"result": "ok"})
            poll.assert_not_called()
            prompt()
            view.activate(win, None, d, None, "Home All")
            api.call_args.args[1]({"result": "ok"})
            check = poll.call_args.args[1]
            self.assertTrue(check())
            self.assertTrue(view.busy)
            d["toolhead"]["homed_axes"] = "xyz"
            self.assertFalse(check())
            self.assertEqual(view.page, "Lane")
            self.assertEqual(view.data(d, None)[0][view.index], action)
            self.assertIsNone(ui.action_needing_home(d, "lane1"))
            view.activate(win, None, d, None, action)
            self.assertEqual((view.page, view.index, view.op), ("Confirm", 0, action))
            self.assertEqual([call.args[0] for call in api.call_args_list], ["G28"] * 3)

    def test_lane_material(self):
        ui = self.ui
        if not ui.AFC:
            self.assertNotIn("AFC", ui.HOME + ui.ADJUST + ui.MORE)
            self.assertTrue(ui.lane_lock({}, "lane2"))
            return
        from kobra_ui.afc_print import JobReview

        d = self.lane_data()
        x = ui.channel(d, "lane2")
        win = mock.Mock(_cur_panels=["main_menu"], dialogs=[], popup_message=None, keyboard=None)
        view = ui.ListView(status=mock.Mock())
        view.home("AFC")

        def select(label):
            items = view.data(d, None)[0]
            view.index = items.index(label)
            view.activate(win, None, d, None, label)

        select("lane2")
        self.assertEqual(view.data(d, None)[0][:3], ("Back", "Color", "Material"))
        self.assertEqual(view.data(d, "paused")[0], ("Back",))
        self.assertEqual(view.data(d, "printing")[0], ("Back",))
        select("Material")
        select("PLA")
        self.assertEqual(view.data(d, None)[0], ("Back",))
        select("Back")
        select("PETG")
        self.assertEqual(view.index, 0)
        win._ws.api.gcode_script.assert_not_called()
        review = mock.Mock(tools={"T0": ("#000000", "PETG", 20)}, draft={"T0": "lane2"})
        self.assertEqual(JobReview.warning(review, "T0", d), "material differs")

        def simulate(script, ack):
            self.assertEqual(script, "SET_MATERIAL LANE=lane2 MATERIAL=PETG")
            x["material"] = "PETG"
            ack({"result": "ok"})
            return True

        win._ws.api.gcode_script.side_effect = simulate
        view.identity = object()
        with (
            mock.patch.object(ui, "get_data", return_value=d),
            mock.patch.object(ui.GLib, "timeout_add_seconds"),
            mock.patch.object(ui.GLib, "idle_add", side_effect=lambda f, arg: f(arg)),
            mock.patch.object(
                ui.threading, "Thread", side_effect=lambda target, daemon: mock.Mock(start=target)
            ),
        ):
            select("Save")
            self.assertEqual(view.edit_note, "Material saved · PETG")
            self.assertEqual(JobReview.warning(review, "T0", d), "")
            self.assertEqual(x["color"], "#000000")
            select("Material")
            select("ABS")
            x["spool_id"] = 42
            select("Save")
            self.assertEqual(view.edit_note, "Material update canceled")
            win._ws.api.gcode_script.assert_called_once()
