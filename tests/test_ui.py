from pathlib import Path
import tempfile
from unittest import mock

from ui_case import UICase


class UITests(UICase):
    def test_startup(self):
        ui = self.ui
        view = ui.ListView(status=mock.Mock())
        view.home("Home")
        home = ui.render("Home", {}, ui.HOME, 0, None, view.lane, "", "")
        self.assertIn("Macros", home)
        self.assertIn("AFC" if ui.AFC else "Extrude", home)
        self.assertTrue(all(name in ui.PATH for name in ui.HOME))

    def test_favorites(self):
        p = self.macros
        with (
            tempfile.TemporaryDirectory() as tmp,
            mock.patch.object(p, "FAVORITES_FILE", Path(tmp) / "favorites.json"),
        ):
            f = p.MacroFavorites("one")
            for name in ("A", "B", "A"):
                f.toggle(name)
            self.assertEqual(p.MacroFavorites("one").names, ["B"])
            self.assertEqual(p.MacroFavorites("two").names, [])

    def test_panel_imports(self):
        import compact_panels
        from kobra_ui import afc_print, wled

        self.assertIs(compact_panels.Offset, self.z_offset.Offset)
        self.assertIs(compact_panels.PrintDirectory, self.print_browser.PrintDirectory)
        self.assertTrue(callable(afc_print.JobReview))
        self.assertTrue(callable(wled.Lights))
        self.assertEqual(self.macros.FAVORITES_FILE.parent, Path(compact_panels.__file__).parent)
