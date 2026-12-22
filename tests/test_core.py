"""Offline tests. These never open a serial port or connect to Moonraker."""
import hmac
import os
from pathlib import Path
import runpy
import sys
from unittest import TestCase, mock

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "host"), str(ROOT / "tools")]
from display_link import iv, rgb565, runs
from flash import sector


class ProfileTests(TestCase):
    def load(self, name):
        with mock.patch.dict(os.environ, KOBRALINK_PRINTER=name):
            return runpy.run_path(str(ROOT / "host/printer_profile.py"))

    def test_standard(self):
        p = self.load("standard")
        self.assertFalse(p["LANES"])
        self.assertNotIn("AFC", p["HOME"] + p["ADJUST"])
        self.assertNotIn("AFC", p["QUERY"])
        self.assertIn("Extrude", p["HOME"])

    def test_afc4(self):
        p = self.load("afc4")
        self.assertEqual(len(p["LANES"]), 4)
        self.assertIn("AFC", p["HOME"])
        self.assertIn("AFC_lane%20lane4", p["QUERY"])
        with self.assertRaises(ValueError):
            self.load("unknown")


class ProtocolTests(TestCase):
    def test_pairing_layout(self):
        key = bytes(range(32))
        blob = sector("192.0.2.10", key, "display", "test-only")
        self.assertEqual(len(blob), 4096)
        self.assertEqual(blob[:8], b"KOBRA05!")
        self.assertEqual(blob[14:46], key)
        self.assertEqual(blob[46:54], b"display\0")
        self.assertEqual(blob[79:89], b"test-only\0")
        self.assertEqual(blob[144:176], hmac.digest(key, blob[8:144], "sha256"))
        with self.assertRaises(ValueError):
            sector("192.0.2.10", key, "á"*17, "test-only")

    def test_tiles(self):
        frame = bytes(320*240*2)
        self.assertEqual(len(list(runs(frame, b""))), 30)
        self.assertFalse(list(runs(frame, frame)))
        now = bytearray(frame)
        now[32] = now[64] = now[-1] = 255
        changes = list(runs(bytes(now), frame))
        self.assertEqual([tuple(h) for h, _ in changes], [(0, 1, 2), (29, 19, 1)])
        self.assertEqual([len(p) for _, p in changes], [512, 256])
        self.assertEqual(len({iv(d, n) for d in (0, 1) for n in range(8)}), 16)

    def test_rgb_order(self):
        image = mock.Mock()
        image.get_n_channels.return_value = 3
        image.get_height.return_value = 240
        image.get_rowstride.return_value = 960
        image.get_pixels.return_value = bytes.fromhex("ff000000ff000000ff") * 25600
        self.assertEqual(rgb565(image), bytes.fromhex("f80007e0001f") * 25600)
