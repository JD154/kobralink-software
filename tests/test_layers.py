from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
from unittest import TestCase, mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "host"))
from kobra_ui import layers


class LayerTests(TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        patch = mock.patch.object(layers, "gcode_root", return_value=self.root)
        self.root_query = patch.start()
        self.addCleanup(patch.stop)
        self.idx = layers.LayerIndex()
        self.addCleanup(self.idx.worker.shutdown)
        self.path = self.root / "part.gcode"
        self.content = b";LAYER_CHANGE\nG1 Z0.2\nG1 Z6\n;LAYER_CHANGE\nG1 Z0.4\n"
        self.path.write_bytes(self.content)
        self.ps = dict(filename=self.path.name, state="printing", info={}, total_duration=1)
        self.sd = dict(file_size=len(self.content), file_position=0)
        self.panel = SimpleNamespace(filename=self.path.name, file_metadata={"layer_count": 2})

    def label(self, pos):
        self.sd["file_position"] = pos
        data = dict(print_stats=self.ps, virtual_sdcard=self.sd)
        self.idx.update(data)
        if self.idx.task:
            self.idx.task.result(timeout=2)
            self.idx.update(data)
        return layers.layer_label(self.panel, data)

    def test_positions_and_paused_z_hop(self):
        self.assertEqual(self.label(0), "0/2")
        self.assertEqual(self.label(14), "1/2")
        self.ps["state"] = "paused"
        self.assertEqual(self.label(self.content.index(b"G1 Z6") + 6), "1/2")
        self.ps["state"] = "printing"
        self.assertEqual(self.label(len(self.content)), "2/2")
        self.root_query.assert_called_once()

    def test_new_job_and_rewind(self):
        self.assertEqual(self.label(len(self.content)), "2/2")
        self.ps["total_duration"] = 0
        self.assertEqual(self.label(14), "1/2")
        self.ps["state"] = "complete"
        self.idx.update({"print_stats": self.ps})
        self.assertIsNone(self.idx.task)
        self.ps.update(state="printing", filename="other.gcode")
        other = b";CHANGE_LAYER\n"
        (self.root / "other.gcode").write_bytes(other)
        self.sd["file_size"] = len(other)
        self.assertEqual(self.label(14), "1/1")
        self.assertEqual(self.root_query.call_count, 3)

    def test_native_counter_wins(self):
        self.ps["info"] = {"current_layer": 9, "total_layer": 77}
        self.assertEqual(self.label(14), "9/77")
        self.root_query.assert_not_called()
        self.ps["info"] = {"current_layer": 0}
        self.assertEqual(self.label(14), "0/2")

    def test_unknown_and_conflicting_counts(self):
        self.ps["info"] = {"total_layer": 100}
        self.assertEqual(self.label(14), "—/100")
        self.ps["info"] = None
        self.assertEqual(self.label(len(self.content) + 1), "—/2")

    def test_binary_offsets_and_footer(self):
        data = ("; pièce\r\n;LAYER:0\r\nG1 X0 ;LAYER:3\r\n;LAYER:1\r\n").encode()
        expected = [data.index(b"G1 X"), len(data)]
        data += b"; layer_change_gcode = ...\n;AFTER_LAYER_CHANGE\n;LAYER_CHANGE\n"
        self.path.write_bytes(data)
        self.assertEqual(layers.boundaries(self.path.name, len(data)), expected)

    def test_marker_across_chunk_boundary(self):
        data = b"X" * (256 * 1024 - 4) + b"\n;LAYER_CHANGE\r\n"
        self.path.write_bytes(data)
        self.assertEqual(layers.boundaries(self.path.name, len(data)), [len(data)])
        self.assertFalse(layers.boundaries(self.path.name, len(data) - 1))
        self.assertFalse(layers.boundaries("../outside.gcode", len(data)))

    def test_read_failure_does_not_break_polling(self):
        self.root_query.side_effect = OSError()
        data = dict(print_stats=self.ps, virtual_sdcard=self.sd)
        self.idx.update(data)
        self.idx.worker.shutdown()
        self.idx.update(data)
        self.assertEqual(layers.layer_label(self.panel, data), "—/2")
        self.root_query.assert_called_once()
