"""The terminal-only front end in headless/ drives the same engine end to end."""

from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from .factory import core_uad

ROOT = Path(__file__).resolve().parent.parent


def load_cli():
    spec = importlib.util.spec_from_file_location("debloater_headless", ROOT / "headless" / "debloater_headless.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class HeadlessTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.script = self.root / "fake-adb"
        shutil.copy(Path(__file__).with_name("fake_adb.py"), self.script)
        self.script.chmod(0o755)
        packages = list(core_uad()) + ["com.example.keep", "com.samsung.android.spay"]
        downloaded = ["com.netflix.mediaclient", "com.example.notes"]
        self.state_path = self.root / "fake-state.json"
        self.state_path.write_text(json.dumps({
            "serial": "FAKE123", "installed": packages,
            "system": [n for n in packages if n not in downloaded], "downloaded": downloaded,
            "disabled": [], "hidden": [], "revoked": [], "appops": {}, "buckets": {},
            "settings": {"wifi_scan_always_enabled": "1", "ble_scan_always_enabled": "1"},
            "uptime": 900.0, "webview": "com.google.android.webview",
            "input_method": "com.google.android.inputmethod.latin/com.android.inputmethod.latin.LatinIME",
            "dialer": "com.google.android.dialer", "sms": "com.google.android.apps.messaging",
        }), encoding="utf-8")
        self.env = mock.patch.dict(os.environ, {
            "FAKE_ADB_STATE": str(self.state_path), "DEBLOATER_HOME": str(self.root / "home")})
        self.env.start()
        self.cli = load_cli()
        meta = {"count": len(core_uad()), "source": "test", "updated": "", "error": "", "url": ""}
        patcher = mock.patch.object(self.cli, "load_uad", lambda *a, **k: (core_uad(), meta))
        patcher.start()
        self.addCleanup(patcher.stop)

    def tearDown(self):
        self.env.stop()
        self.tmp.cleanup()

    def run_cli(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = self.cli.main(["--adb", str(self.script), *args])
        return code, out.getvalue(), err.getvalue()

    def installed(self):
        return set(json.loads(self.state_path.read_text(encoding="utf-8"))["installed"])

    def test_list_changes_nothing(self):
        before = self.installed()
        code, out, _ = self.run_cli("--list")
        self.assertEqual(code, 0)
        self.assertIn("Review list", out)
        self.assertEqual(self.installed(), before)

    def test_refuses_to_apply_without_confirmation_in_a_script(self):
        before = self.installed()
        code, _out, err = self.run_cli("--preset", "minimal")
        self.assertEqual(code, 2)
        self.assertIn("--yes", err)
        self.assertEqual(self.installed(), before)

    def test_apply_then_undo(self):
        before = self.installed()
        code, out, _ = self.run_cli("--preset", "minimal", "--yes", "--no-restart", "--no-report")
        self.assertIn(code, (0, 1), out)
        self.assertIn("Undo files", out)
        self.assertLess(len(self.installed()), len(before))

        sessions = list((self.root / "home" / "sessions").glob("*"))
        self.assertTrue(any((s / "rollback.sh").exists() and (s / "rollback.bat").exists() for s in sessions))

        code, out, err = self.run_cli("--undo", "latest", "--yes")
        self.assertEqual(code, 0, out + err)
        self.assertIn("Restored", out)
        self.assertIn("com.samsung.android.dynamiclock", self.installed())

    def test_unknown_select_id_is_rejected(self):
        code, _out, err = self.run_cli("--select", "ZZ99", "--yes")
        self.assertEqual(code, 2)
        self.assertIn("Unknown item id", err)

    def test_demo_is_read_only(self):
        code, out, _ = self.run_cli("--demo")
        self.assertEqual(code, 0)
        self.assertIn("read-only", out)


if __name__ == "__main__":
    unittest.main()
