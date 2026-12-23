from types import SimpleNamespace
from unittest import mock

from ui_case import UICase


class JobDisplayTests(UICase):
    def setUp(self):
        from kobra_ui import job_display

        self.job = job_display
        self.name = "Parts/Cable bracket & clip_0.20mm_PETG_KobraGo_57m19s.gcode"
        self.panel = SimpleNamespace(filename=self.name, file_metadata={})
        self.stats = dict(filename=self.name, state="printing", total_duration=300)
        self.afc = dict(current_toolchange=0, number_of_toolchanges=0, error_state=False)
        self.data = dict(print_stats=self.stats, AFC=self.afc)

    def metric(self, afc=True):
        with mock.patch.object(self.job, "AFC", afc):
            return self.job.job_metric(self.panel, self.data)

    def test_elapsed_while_printing_and_paused(self):
        self.data["motion_report"] = {"live_velocity": 125.4}
        self.assertEqual(self.metric()[0], "Elapsed 5m 00s")
        self.stats.update(state="paused", total_duration=3900)
        self.assertEqual(self.metric()[0], "Elapsed 1h 05m")

    def test_elapsed_fallback(self):
        self.stats.pop("total_duration")
        self.assertEqual(self.metric()[0], "Elapsed —")
        self.stats["print_duration"] = 71
        self.assertEqual(self.metric()[0], "Elapsed 1m 11s")

    def test_first_change_and_error_priority(self):
        self.afc["number_of_toolchanges"] = 13
        self.assertEqual(self.metric()[0], "AFC changes 0/13")
        self.afc["current_toolchange"] = 3
        self.assertEqual(self.metric()[0], "AFC changes 3/13")
        self.assertEqual(self.metric(afc=False)[0], "Elapsed 5m 00s")
        self.afc.update(error_state=True, number_of_toolchanges=0)
        self.assertEqual(self.metric(), ("AFC error", self.ui.RED))

    def test_metadata_must_match_job(self):
        self.panel.file_metadata["filament_change_count"] = 7
        self.assertEqual(self.metric()[0], "AFC changes 0/7")
        self.afc.clear()
        self.assertEqual(self.metric()[0], "AFC —/7")
        self.panel.filename = "different.gcode"
        self.assertEqual(self.metric()[0], "Elapsed 5m 00s")

    def title(self, seconds):
        with mock.patch.object(self.job, "time", SimpleNamespace(monotonic=lambda: seconds)):
            return self.job.job_filename(self.panel, self.stats)

    def test_short_names_stay_still(self):
        self.stats["filename"] = "parts/clip.gcode"
        title = self.title(0)
        self.assertNotIn("clip-path", title)
        self.assertNotIn("parts/", title)
        self.assertEqual(title, self.title(1))
        self.assertEqual(title, self.title(2))

    def test_long_name_scrolls_holds_and_restarts(self):
        first = self.title(0)
        self.assertIn("clip-path", first)
        self.assertIn("bracket &amp; clip", first)
        self.assertIn("57m19s.gcode", first)
        self.assertEqual(first, self.title(1))
        self.assertNotEqual(first, self.title(2))
        travel = round(self.job.width(self.name.split("/")[-1], 130, False) / 10) - 212
        end = 1.5 + travel / 24
        for t in range(3, int(end) + 1):
            self.title(t)
        last = self.title(end + 0.1)
        self.assertNotEqual(last, first)
        self.assertEqual(last, self.title(end + 1))
        self.assertEqual(first, self.title(end + 2))
        self.title(end + 3)
        self.assertNotEqual(first, self.title(end + 4))
        self.stats["total_duration"] = 0
        self.assertEqual(first, self.title(end + 5))
