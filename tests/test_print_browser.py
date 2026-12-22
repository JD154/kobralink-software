from unittest import mock

from ui_case import UICase


class PrintHistoryTests(UICase):
    def setUp(self):
        from kobra_ui import print_history

        self.history = print_history
        self.hub = print_history.PrintHub()
        self.hub.select("recent")
        self.panel = mock.Mock()
        self.path = "parts/base.gcode"
        self.meta = {"modified": 1, "size": 100}
        self.panel._files.files = {self.path: self.meta}
        self.win = mock.Mock(
            _cur_panels=["main_menu", "gcodes"], dialogs=[], popup_message=None, panels={"gcodes": self.panel}
        )
        self.panel._screen = self.win
        self.source = mock.Mock()
        self.source.read.return_value = self.lane_data()
        self.timer = mock.Mock()
        patch = mock.patch.object(print_history.GLib, "timeout_add_seconds", self.timer)
        patch.start()
        self.addCleanup(patch.stop)

    def job(self, path, end, **kwargs):
        return dict(filename=path, end_time=end, status="completed", **kwargs)

    def test_newest_completion_first_by_full_path(self):
        other = "base.gcode"
        files = {self.path: self.meta, other: dict(modified=300)}
        jobs = [self.job(self.path, 10), self.job(other, 400), self.job(self.path, 500)]
        recent = self.history.recent_jobs(jobs, files)
        self.assertEqual(list(recent), [self.path, other])
        self.assertEqual(recent[self.path]["end_time"], 500)
        files = {f"{i}.gcode": {} for i in range(30)}
        recent = self.history.recent_jobs([self.job(p, i) for i, p in enumerate(files)], files)
        self.assertEqual(list(recent), list(reversed(files))[:20])

    def test_skip_missing_changed_and_incomplete(self):
        jobs = [
            self.job("gone.gcode", 10),
            self.job(self.path, 20, exists=False),
            self.job(self.path, 30, metadata={"modified": 2}),
            dict(self.job(self.path, 40), status="cancelled"),
            dict(self.job(self.path, 50), status="error"),
        ]
        self.assertEqual(self.history.recent_jobs(jobs, self.panel._files.files), {})

    def test_history_timeout_keeps_all_files_and_ignores_late_response(self):
        self.assertEqual(self.hub.rows(self.panel)[0].target, "all")
        callback = self.win._ws.send_method.call_args.args[2]
        self.timer.call_args.args[1]()
        callback({"result": {"jobs": [self.job(self.path, 1)]}})
        self.assertEqual(self.hub.message, "History unavailable")
        self.assertEqual(self.hub.rows(self.panel)[0].target, "all")

    def check_file(self):
        self.hub.jobs = {self.path: self.job(self.path, 1, metadata=self.meta)}
        self.hub.review(self.win, self.panel, self.source, self.path)
        method, params, callback = self.win._ws.send_method.call_args.args
        self.assertEqual((method, params), ("server.files.metadata", {"filename": self.path}))
        return callback

    def test_only_current_file_can_open_review(self):
        self.check_file()({"result": dict(self.meta, size=101)})
        self.check_file()({"error": "File not found"})
        stale = self.check_file()
        self.hub.cancel_check()
        stale({"result": self.meta})
        self.panel.confirm_print.assert_not_called()
        self.check_file()({"result": self.meta})
        self.panel.confirm_print.assert_called_once_with(None, self.path)
        self.win._ws.api.print_start.assert_not_called()

    def test_state_change_during_check(self):
        callback = self.check_file()
        self.source.read.return_value["print_stats"]["state"] = "printing"
        callback({"result": self.meta})
        self.panel.confirm_print.assert_not_called()
        self.assertEqual(self.hub.note, "Printer not ready")


class PrintBrowserTests(UICase):
    def test_print_listing(self):
        listing = self.print_browser.PrintDirectory.listing
        data = {
            "dirs": [dict(dirname="parts", modified=1, size=0), dict(dirname=".thumbs")],
            "files": [dict(filename="case.gcode", modified=2, size=100), dict(filename="notes.txt")],
        }
        self.assertEqual(
            set(listing("gcodes/build", data)), {(True, "gcodes/build/parts"), (False, "build/case.gcode")}
        )
        self.assertEqual(listing("gcodes", {"dirs": [], "files": []}), {})
        self.assertIsNone(listing("gcodes", {"dirs": []}))
        self.assertIsNone(listing("gcodes", {"dirs": [], "files": [dict(filename="bad.gcode")]}))

    def test_print_directory_reconcile(self):
        sync = self.print_browser.PrintDirectory()
        panel = mock.Mock()
        panel._files.files = {"case.gcode": dict(modified=2, size=100)}
        active = [(mock.Mock(), (False, "case.gcode"), (2, 100))]
        item = dict(filename="case.gcode", modified=2, size=100)
        sync.reconcile(panel, active, {(False, "case.gcode"): item})
        panel.create_item.assert_not_called()
        panel._files.add_file.assert_not_called()
        item["modified"] = 3
        sync.reconcile(panel, active, {(False, "case.gcode"): item})
        panel.flowbox.remove.assert_called_once_with(active[0][0])
        panel._gtk.clear_file_image_cache.assert_called_once_with()
        panel._files.add_file.assert_called_once_with(dict(item, path="case.gcode", root="gcodes"))
        panel.create_item.assert_called_once_with(item)
        panel.flowbox.add.assert_called_once()
        sync.reconcile(panel, active, {})
        panel._files.remove_file.assert_called_once_with("case.gcode")

    def test_print_directory_duplicates(self):
        sync = self.print_browser.PrintDirectory()
        panel = mock.Mock()
        panel._files.files = {"case.gcode": dict(modified=2, size=100)}
        key = (False, "case.gcode")
        rows = [(mock.Mock(), key, (2, 100)), (mock.Mock(), key, (2, 100))]
        sync.reconcile(panel, rows, {key: dict(filename=key[1], modified=2, size=100)})
        panel.flowbox.remove.assert_called_once_with(rows[1][0])
        panel.create_item.assert_not_called()
        panel._files.remove_file.assert_not_called()

    def test_print_directory_sync(self):
        sync = self.print_browser.PrintDirectory()
        panel = mock.Mock(loading=False, showing_rename=False, cur_directory="gcodes")
        query = panel._screen._ws.api.get_dir_info
        reply = {"result": {"dirs": [], "files": []}}
        with (
            mock.patch.object(sync, "visible", return_value={}) as visible,
            mock.patch.object(sync, "reconcile") as refresh,
            mock.patch.object(self.print_browser.time, "monotonic", return_value=10) as clock,
        ):
            sync.update(panel)
            sync.update(panel)
            query.assert_called_once_with(mock.ANY, "gcodes")
            first = query.call_args.args[0]
            first(reply)
            visible.return_value = {(False, "new.gcode"): (1, 100)}
            sync.update(panel)
            refresh.assert_not_called()
            clock.return_value += 1
            sync.update(panel)
            late = query.call_args.args[0]
            clock.return_value += 5
            sync.update(panel)
            late(reply)
            sync.update(panel)
            refresh.assert_not_called()
            query.call_args.args[0](reply)
            sync.update(panel)
            refresh.assert_called_once()
            clock.return_value += 5
            sync.update(panel)
            panel.cur_directory = "gcodes/subdir"
            query.call_args.args[0](reply)
            sync.update(panel)
            refresh.assert_called_once()
            panel.loading = True
            clock.return_value += 10
            sync.update(panel)
            self.assertEqual(query.call_count, 4)
