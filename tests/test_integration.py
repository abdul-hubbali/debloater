"""Integration test: scan, review, apply, restart, report and undo with a fake adb."""

from __future__ import annotations

import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path

from debloater.adb import Adb
from debloater.apply import apply_selection
from debloater.catalog import build_plan, items_by_id
from debloater.finish import collect_after, restart_phone
from debloater.scan import scan_phone
from debloater.undo import undo_all
from debloater.work import Job, Session

from .factory import core_uad


class IntegrationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.script = self.root / "fake-adb"
        shutil.copy(Path(__file__).with_name("fake_adb.py"), self.script)
        self.script.chmod(0o755)
        self.state_path = self.root / "fake-state.json"
        packages = list(core_uad()) + ["com.example.keep", "com.unknown.package", "com.samsung.android.spay"]
        downloaded = ["com.netflix.mediaclient", "com.example.notes"]
        self.state = {
            "serial": "FAKE123",
            "installed": packages,
            "system": [name for name in packages if name not in downloaded],
            "downloaded": downloaded,
            "disabled": [],
            "hidden": [],
            "revoked": [],
            "appops": {},
            "buckets": {},
            "settings": {"wifi_scan_always_enabled": "1", "ble_scan_always_enabled": "1"},
            "uptime": 900.0,
            "webview": "com.google.android.webview",
            "input_method": "com.google.android.inputmethod.latin/com.android.inputmethod.latin.LatinIME",
            "dialer": "com.google.android.dialer",
            "sms": "com.google.android.apps.messaging",
        }
        self.state_path.write_text(json.dumps(self.state), encoding="utf-8")
        os.environ["FAKE_ADB_STATE"] = str(self.state_path)
        self.adb = Adb(str(self.script), "FAKE123")
        self.session = Session.create(self.root / "sessions")

    def tearDown(self):
        os.environ.pop("FAKE_ADB_STATE", None)
        self.tmp.cleanup()

    def test_full_flow(self):
        scan = scan_phone(self.adb, self.session.directory, Job("scan"))
        self.assertEqual(scan["device"]["sdk"], 33)
        self.assertEqual(scan["counts"]["installed"], len(self.state["installed"]))
        self.assertIn("com.android.launcher3", scan["protected"])
        self.assertIn("com.google.android.dialer", scan["protected"])
        self.assertIn("com.google.android.inputmethod.latin", scan["protected"])
        self.assertIn("com.google.android.webview", scan["protected"])

        uad = core_uad()
        plan = build_plan(scan, uad, {"count": len(uad), "source": "test"})
        items = items_by_id(plan)

        def item_for(package: str) -> dict:
            match = [item for item in items.values() if item.get("pkg") == package]
            self.assertTrue(match, package)
            return match[0]

        feed = item_for("com.samsung.android.dynamiclock")
        store = item_for("com.sec.android.app.samsungapps")
        downloaded = item_for("com.netflix.mediaclient")
        expert = item_for("com.example.expert")
        setting = next(item for item in items.values() if item["kind"] == "setting")
        self.assertEqual(feed["action"], "uninstall")
        self.assertEqual(store["action"], "mute")
        self.assertTrue(downloaded["downloaded"])
        self.assertEqual(expert["action"], "disable")
        self.assertEqual(setting["kind"], "setting")

        summary = apply_selection(
            self.adb, self.session, plan, scan,
            [feed["id"], store["id"], downloaded["id"], expert["id"], setting["id"]],
            "restrict", Job("apply"),
        )
        self.assertEqual(summary["counts"]["removed"], 2)
        self.assertEqual(summary["counts"]["muted"], 1)
        self.assertEqual(summary["counts"]["disabled"], 1)
        self.assertEqual(summary["counts"]["setting"], 1)

        state = json.loads(self.state_path.read_text(encoding="utf-8"))
        self.assertNotIn("com.samsung.android.dynamiclock", state["installed"])
        self.assertNotIn("com.netflix.mediaclient", state["installed"])
        self.assertIn("com.example.expert", state["disabled"])
        self.assertEqual(state["settings"]["wifi_scan_always_enabled"], "0")
        self.assertEqual(state["appops"]["com.sec.android.app.samsungapps|POST_NOTIFICATION"], "ignore")

        log = (self.session.directory / "removal_log.csv").read_text(encoding="utf-8")
        self.assertIn("package_or_setting", log)
        self.assertIn("com.samsung.android.dynamiclock", log)
        rollback = (self.session.directory / "rollback.sh").read_text(encoding="utf-8")
        self.assertIn("install-existing", rollback)
        self.assertIn("pm enable", rollback)
        netflix_undo = [entry for entry in self.session.undo if entry["package"] == "com.netflix.mediaclient"]
        self.assertTrue(netflix_undo and not netflix_undo[0]["restorable"])

        restart = restart_phone(self.adb, self.session, scan, summary, Job("restart"))
        self.assertTrue(restart["booted_at"])

        report = collect_after(
            self.adb, self.session, scan, plan, summary, Job("report"),
            min_uptime=0, restarted=True,
        )
        self.assertTrue((self.session.directory / "report.md").exists())
        self.assertTrue(report["rows"])
        self.assertFalse(any("not restarted" in warning for warning in report["warnings"]))
        self.assertTrue(any(row["measure"] == "Apps installed for me" for row in report["rows"]))
        self.assertTrue(report["not_restorable"])

        undo = undo_all(self.adb, self.session, Job("undo"))
        self.assertGreater(undo["counts"]["restored"], 0)
        self.assertGreaterEqual(undo["counts"]["skipped"], 1)
        state = json.loads(self.state_path.read_text(encoding="utf-8"))
        self.assertIn("com.samsung.android.dynamiclock", state["installed"])
        self.assertNotIn("com.example.expert", state["disabled"])
        self.assertIn("com.netflix.mediaclient", undo["skipped"][0].values())


if __name__ == "__main__":
    unittest.main()
