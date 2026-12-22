"""A minimal V1.4 display on a local socket pair. No printer or Wi-Fi needed."""
from concurrent.futures import ThreadPoolExecutor
import hmac
import os
from pathlib import Path
import socket
import sys
from unittest import TestCase, mock

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "host"))
from display_link import exact, iv, serve


class DisplayTests(TestCase):
    def test_display_session(self):
        key = os.urandom(32)
        black = bytes(320 * 240 * 2)
        changed = b"\xf8\x00" + black[2:]
        frames = iter((black, changed, changed))
        stats = mock.Mock(command=0, light_command=0, light=None, sample=b"")
        control = mock.Mock(return_value=3)

        server, client = socket.socketpair()
        with ThreadPoolExecutor(1) as pool, server, client:
            client.settimeout(5)
            task = pool.submit(serve, server, key, lambda: next(frames, changed), control, 10, stats)
            mix = exact(client, 32) + os.urandom(32)
            client.sendall(mix[32:] + hmac.digest(key, b"\x07" + mix, "sha256"))
            aes = AESGCM(hmac.digest(key, b"\x02" + mix, "sha256"))
            rx = 0
            for seq in range(3):
                tiles = []
                while True:
                    header = exact(client, 3)
                    length = 256 * header[2] if header[0] < 30 else 2
                    data = aes.decrypt(iv(0, rx), exact(client, length + 16), header)
                    rx += 1
                    if header[0] == 30:
                        self.assertEqual(data, bytes([3, 0]))
                        break
                    tiles.append((tuple(header), data))
                if seq == 0:
                    self.assertEqual(tiles, [((row, 0, 20), bytes(5120)) for row in range(30)])
                elif seq == 1:
                    self.assertEqual(tiles, [((0, 0, 1), changed[:256])])
                else:
                    self.assertEqual(tiles, [])
                    # A corrupted ACK must be rejected before processing knob input.
                    client.sendall(bytes(30))
                    break
                knob = (seq + 1).to_bytes(4, "big") + bytes(4)
                client.sendall(aes.encrypt(iv(1, seq), knob + bytes([210, 16, 1, 5, 20, 255]), None))

            from cryptography.exceptions import InvalidTag
            with self.assertRaises(InvalidTag):
                task.result(timeout=5)
            self.assertEqual(stats.ack.call_count, 2)
            self.assertEqual(control.call_args_list, [mock.call(bytes(8)),
                                                     mock.call(bytes(3) + b"\x01" + bytes(4)),
                                                     mock.call(bytes(3) + b"\x02" + bytes(4))])
