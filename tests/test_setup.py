"""Installer tests. No real service, printer, USB, SSH or package manager."""

from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
from unittest import TestCase, mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import kobralink as ui
from tools import flash, setup_host as host, setup_status as status


class SetupTests(TestCase):
    def setUp(self):
        self.output = io.StringIO()
        capture = redirect_stdout(self.output)
        capture.__enter__()
        self.addCleanup(capture.__exit__, None, None, None)
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.root = self.base / "kobralink"
        self.unit = self.base / status.SERVICE
        self.config = {"host": "192.168.1.50", "port": flash.PORT, "profile": "standard"}
        self.patch(host, "ROOT", self.root)
        self.patch(host, "UNIT", self.unit)
        self.patch(host, "require_host")
        self.patch(status, "moonraker", return_value={"status": {"print_stats": {"state": "standby"}}})
        self.run_cmd = self.patch(
            subprocess, "run", return_value=subprocess.CompletedProcess([], 0, "active")
        )

    def patch(self, obj, name, *args, **kwargs):
        p = mock.patch.object(obj, name, *args, **kwargs)
        self.addCleanup(p.stop)
        return p.start()

    def installed(self):
        self.unit.write_bytes((host.SOURCE / status.SERVICE).read_bytes())
        folder = self.root / "host"
        folder.mkdir(parents=True)
        (folder / "bridge.py").touch()
        (folder / "link.key").write_bytes(bytes(32))
        (folder / "macro-favorites.json").write_text("[]")
        host.write_settings(self.config)

    def menu(self, *values):
        with mock.patch("builtins.input", side_effect=(*values, "0")):
            ui.main()

    def test_invalid_choice_and_back(self):
        self.menu("bad", "3", "0", "6")
        self.assertIn("Choose a number", self.output.getvalue())
        self.run_cmd.assert_not_called()

    def test_install_confirmation_and_profile(self):
        self.patch(host, "check_binding")
        self.patch(host, "addresses", return_value=[self.config["host"]])
        self.patch(ui.shutil, "which", return_value="program")
        self.menu("1", "", "2", "y", "y", "n")
        self.run_cmd.assert_not_called()
        self.menu("1", "", "2", "n", "n", "y")
        self.run_cmd.assert_called_once_with(
            ["bash", str(host.SOURCE / "install.sh"), self.config["host"], "afc4"], check=True
        )

    def test_update_keeps_address_and_profile(self):
        self.installed()
        self.patch(host, "check_binding")
        self.menu("5", "y")
        self.assertEqual(self.run_cmd.call_args.args[0][-2:], [self.config["host"], "standard"])
        self.assertEqual(host.settings(), self.config)

    def test_change_profile_only(self):
        self.installed()
        restart = self.patch(host, "restart")
        self.menu("2", "2", "y")
        restart.assert_called_once()
        self.assertEqual(host.settings(), dict(self.config, profile="afc4"))
        self.assertEqual((self.root / "host/link.key").read_bytes(), bytes(32))
        self.assertEqual((self.root / "host/macro-favorites.json").read_text(), "[]")

    def test_profile_restore_on_failure(self):
        self.installed()
        self.patch(host, "restart", side_effect=RuntimeError("Startup failed"))
        self.menu("2", "2", "y")
        self.assertEqual(host.settings(), self.config)
        self.assertIn("Restored", self.output.getvalue())

    def test_paused_job_blocks_changes(self):
        self.installed()
        status.moonraker.return_value = {"status": {"print_stats": {"state": "paused"}}}
        self.menu("2", "2", "6")
        self.run_cmd.assert_not_called()
        self.assertEqual(host.settings(), self.config)

    def test_uninstall_confirmation_and_backup(self):
        self.installed()
        self.menu("6", "yes")
        self.run_cmd.assert_not_called()
        self.assertTrue(self.unit.is_file())
        self.menu("6", "UNINSTALL")
        self.assertFalse(self.unit.exists())
        self.assertFalse(self.root.exists())
        (backup,) = self.base.glob("kobralink-backup-*")
        self.assertTrue((backup / status.SERVICE).is_file())
        self.assertEqual(json.loads((backup / "kobralink/host/link.json").read_text()), self.config)

    def test_uninstall_rejects_unrelated_service(self):
        self.installed()
        self.unit.write_text("another application")
        self.menu("6", "UNINSTALL")
        self.run_cmd.assert_not_called()
        self.assertTrue(self.root.exists())

    def test_build_only(self):
        self.patch(ui, "platformio_python", return_value="python")
        self.menu("3", "")
        self.run_cmd.assert_called_once_with(
            ["python", str(ui.ROOT / "tools/flash.py"), "--check"], check=True
        )

    def test_flash_port_selection(self):
        self.patch(ui, "platformio_python", return_value="python")
        self.patch(ui.shutil, "which", return_value="ssh")
        self.run_cmd.return_value.stdout = json.dumps([["COM1", "Serial"], ["COM4", "USB device"]])
        self.menu("3", "2", "user@192.168.1.50", "y", "2")
        self.assertEqual(
            self.run_cmd.call_args.args[0][-4:], ["--server", "user@192.168.1.50", "--port", "COM4"]
        )

    def test_ssh_diagnostics_use_status_script(self):
        self.patch(ui, "LINUX", False)
        self.patch(ui.shutil, "which", return_value="ssh")
        self.menu("4", "user@192.168.1.50")
        self.run_cmd.assert_called_once()
        self.assertEqual(self.run_cmd.call_args.args[0][-3:], ["user@192.168.1.50", "python3", "-"])
        self.assertEqual(self.run_cmd.call_args.kwargs["input"], Path(status.__file__).read_bytes())

    def test_status_requires_current_marker(self):
        marker = self.patch(status, "live_marker", side_effect=[False, True, True])
        self.patch(ui, "LINUX", True)
        self.menu("4", "n", "4", "n")
        self.assertEqual(marker.call_count, 3)
        self.assertIn("Waiting for", self.output.getvalue())
        self.assertIn("acknowledged", self.output.getvalue())

    def test_reject_invalid_destinations(self):
        for value in ("-x@192.168.1.50", "user@127.0.0.1", "user@192.0.2.10", "user@hostname", "user@"):
            with self.assertRaises(ValueError):
                flash.server_address(value)

    def test_flash_requires_exact_confirmation(self):
        self.patch(flash, "images", return_value=("tool", []))
        self.patch(flash.getpass, "getpass", return_value="test-only")
        self.patch(sys, "argv", ["flash.py", "--server", "user@192.168.1.50", "--port", "COM4"])
        self.run_cmd.return_value.stdout = bytes(32)
        with mock.patch("builtins.input", side_effect=["example", "no"]), self.assertRaises(SystemExit):
            flash.main()
        self.assertEqual(self.run_cmd.call_count, 2)
        self.assertEqual(self.run_cmd.call_args.args[0][0], "ssh")
        self.assertNotIn("test-only", self.output.getvalue())
