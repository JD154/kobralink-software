from unittest import mock

from ui_case import UICase


class BedTests(UICase):
    def test_mesh_orientation(self):
        mesh = self.mesh
        raw = ((0.1, 0.2, 0.3), (-0.4, 0.0, 0.5))
        limits = (5, 10, 65, 30)
        m = mesh.make_mesh("test", raw, limits)
        self.assertEqual(m.points[0], (0, 0, 5, 30, -0.4))
        self.assertEqual(m.points[-1], (1, 2, 65, 10, 0.3))
        self.assertEqual((m.low, m.high), (-0.4, 0.5))
        for flip_x, flip_y, rot, coord in [
            (True, False, 0, (65, 30)),
            (False, True, 0, (5, 10)),
            (False, False, 90, (5, 10)),
            (False, False, 270, (65, 30)),
            (True, True, 180, (5, 30)),
        ]:
            r = mesh.make_mesh("test", raw, limits, flip_x, flip_y, rot)
            self.assertEqual(r.grid[0][0][:2], coord)
            self.assertEqual(len(r.points), 6)
        self.assertIn("0.200", mesh.tiles(m))
        self.assertIn("-0.40000", mesh.inspect(m, 0))
        self.assertIn("Point 6 / 6", mesh.inspect(m, 5))

    def test_mesh_four_column_labels(self):
        mesh = self.mesh
        limits = (0, 0, 90, 100)
        data = ((-0.13625, -0.105, -0.004, 0.075),) * 3
        m = mesh.make_mesh("sample", data, limits)
        cells = mesh.tiles(m)
        self.assertEqual(cells.count("<text "), 12)
        for label in ("-0.14", "-0.11", "0.00", "0.08"):
            self.assertEqual(cells.count(f">{label}</text>"), 3)
        self.assertIn("-0.13625", mesh.inspect(m, 8))
        rotated = mesh.make_mesh("sample", data, limits, rotation=90)
        self.assertIn(">-0.136</text>", mesh.tiles(rotated))
        dense = mesh.make_mesh("dense", ((0.1,) * 7,) * 7, limits)
        self.assertNotIn("<text ", mesh.tiles(dense))

    def test_mesh_invalid_and_flat(self):
        mesh = self.mesh
        limits = (-10, -10, 10, 10)
        for data in ((), ((1,),), ((1, 2), (3,)), ((0, 0), (float("nan"), 1))):
            self.assertIsNone(mesh.make_mesh("test", data, limits))
        m = mesh.make_mesh("Round", ((0.0,) * 3,) * 3, limits, radius=10)
        self.assertEqual(len(m.points), 5)
        self.assertEqual(m.high, m.low)
        self.assertIn("rect", mesh.tiles(m))

    def test_mesh_preview_and_calibrate(self):
        from types import SimpleNamespace

        mesh = self.mesh
        orient = SimpleNamespace(invert_x=False, invert_y=False, rotation=0)
        p = SimpleNamespace(
            _printer=mock.Mock(),
            labels={"map": orient},
            mesh_radius=None,
            show_create=False,
            profiles={},
            pending_removals=set(),
            buttons={k: mock.Mock() for k in ("add", "clear", "calib")},
        )
        saved = dict(points=[[0, 1], [2, 3]], mesh_params=dict(min_x=0, min_y=1, max_x=5, max_y=7))
        state = dict(
            mesh_min=[10, 20],
            mesh_max=[110, 120],
            profile_name="sample",
            probed_matrix=[[0.1, 0.2], [0.3, 0.4]],
            profiles={"test": saved},
        )
        p._printer.get_stat.return_value = state
        p._printer.available_commands = {}
        p.profiles["test"] = dict(name=mock.Mock(), save=None, delete=None)
        rows = mesh.rows(p, [])
        self.assertEqual([r.name for r in rows], ["Inspect", "Profiles", "Calibrate"])
        self.assertIn("0.3000 mm", mesh.dashboard(p, rows, 0))
        self.assertEqual(rows[1].target[0].target[0].target.high, 3.0)
        self.assertEqual(rows[0].target.high, 0.4)
        p.profiles["test"]["name"].clicked.assert_not_called()
        d = self.lane_data()
        win = mock.Mock(
            _cur_panels=["main_menu", "bed_mesh"],
            panels={"bed_mesh": p},
            dialogs=[],
            keyboard=None,
            popup_message=None,
        )
        send = win._ws.api.gcode_script
        with (
            mock.patch.object(mesh, "get_data", return_value=d),
            mock.patch.object(mesh.GLib, "timeout_add_seconds"),
        ):
            d["print_stats"]["state"] = "printing"
            mesh.execute(win, p, rows[-1], ())
            d["print_stats"]["state"] = "standby"
            d["toolhead"]["homed_axes"] = ""
            mesh.execute(win, p, rows[-1], ())
            send.assert_not_called()
            plan = mesh.plan(p, rows[-1], d)
            mesh.execute(win, p, rows[-1], plan)
            mesh.execute(win, p, rows[-1], plan)
            send.assert_called_once()
            self.assertEqual(send.call_args.args[0], "G28\nBED_MESH_CALIBRATE")
            self.assertIn("Measuring the bed", mesh.dashboard(p, mesh.rows(p, []), 0))
            send.call_args.args[1]({"result": "ok"})
            self.assertIsNone(p._kb_mesh_busy)
        state["probed_matrix"] = []
        self.assertIn("No mesh loaded", mesh.dashboard(p, mesh.rows(p, []), 0))

    def bed_fixture(self):
        from types import SimpleNamespace

        positions = dict(fr=[30, 10], bl=[10, 30], fl=[10, 10], br=[30, 30])
        config = dict(screw1="15, 8", screw2="35, 8", screw3="35, 28", screw4="15, 28")
        p = SimpleNamespace(
            screw_positions=positions,
            x_offset=-5,
            y_offset=2,
            buttons={k: mock.Mock() for k in (*positions, "dm", "screws")},
            _printer=mock.Mock(),
        )
        p._printer.config_section_exists.return_value = False
        p._printer.get_config_section.return_value = config
        p._printer.get_stat.return_value = {
            "results": {
                k: dict(is_base=k == "screw2", z=-0.125, sign="CCW", adjust=v)
                for k, v in zip(config, ("01:15", "00:00", "00:12", "00:00"))
            }
        }
        return p

    def test_bed_coordinates_and_turns(self):
        sm, p = self.bed_screws, self.bed_fixture()
        rows = sm.bed_rows(p, [])
        self.assertEqual(
            [r.name for r in rows[1:-1]], ["Rear left", "Rear right", "Front left", "Front right"]
        )
        self.assertEqual([r.value for r in rows[1:-1]], ["No turn", "CCW 12 min", "CCW 450°", "Reference"])
        self.assertIn("Check front left first", sm.draw_bed(rows, 0))
        self.assertIn("Counterclockwise", sm.draw_screw(rows[2].target))
        self.assertIn("72° total", sm.draw_screw(rows[2].target))
        self.assertIn("1x + 15 min", sm.draw_screw(rows[3].target))
        self.assertIn("Leave as is", sm.draw_screw(rows[4].target))
        for b in p.buttons.values():
            b.clicked.assert_not_called()

    def test_bed_missing_and_manual(self):
        sm, p = self.bed_screws, self.bed_fixture()
        status = p._printer.get_stat.return_value
        status["error"] = True
        self.assertIn("Limit exceeded", sm.draw_bed(sm.bed_rows(p, []), 0))
        del status["results"]["screw1"]
        self.assertEqual(sm.screw_readings(p), ({}, "Check readings"))
        status.clear()
        self.assertIn("Measure screws", sm.draw_bed(sm.bed_rows(p, []), 0))
        del p.buttons["screws"]
        self.assertEqual([r.kind for r in sm.bed_rows(p, [])], ["bed_move"] * 4 + ["bed_disable"])

    def test_bed_confirmation_and_failure(self):
        sm, p = self.bed_screws, self.bed_fixture()
        d = self.lane_data()
        row = sm.bed_rows(p, [])[0]
        win = mock.Mock(
            _cur_panels=["main_menu", "bed_level"],
            panels={"bed_level": p},
            dialogs=[],
            popup_message=None,
            keyboard=None,
        )
        send = win._ws.api.gcode_script
        with (
            mock.patch.object(sm, "get_data", return_value=d),
            mock.patch.object(sm.GLib, "timeout_add_seconds"),
        ):
            d["print_stats"]["state"] = "paused"
            sm.run_bed_action(win, p, row, ())
            d["print_stats"]["state"] = "standby"
            d["toolhead"]["homed_axes"] = ""
            sm.run_bed_action(win, p, row, ())
            send.assert_not_called()
            plan = sm.bed_plan(p, row, d)
            self.assertIn("Home All", sm.bed_prompt(row, plan, False))
            sm.run_bed_action(win, p, row, plan)
            sm.run_bed_action(win, p, row, plan)
            send.assert_called_once()
            self.assertEqual(send.call_args.args[0], "G28\nSCREWS_TILT_CALCULATE")
            self.assertNotIn("Reference", sm.draw_bed(sm.bed_rows(p, []), 0))
            send.call_args.args[1]({"error": {}})
            self.assertIn("Probe failed", sm.draw_bed(sm.bed_rows(p, []), 0))
            sm.run_bed_action(win, p, row, plan)
            send.call_args.args[1]({"result": "ok"})
            self.assertIn("Reference", sm.draw_bed(sm.bed_rows(p, []), 0))
