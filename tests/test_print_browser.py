from unittest import mock

from ui_case import UICase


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
