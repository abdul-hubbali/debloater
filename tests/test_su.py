"""The optional su fallback: opt-in per app, disable only, never uninstall."""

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

from debloater.adb import Adb
from debloater.apply import apply_selection
from debloater.catalog import build_plan, items_by_id
from debloater.scan import scan_phone
from debloater.undo import undo_all
from debloater.work import Job, Session

from .factory import core_uad

ROOT = Path(__file__).resolve().parent.parent
VIVO = "com.vivo.appstore"
YOUTUBE = "com.google.android.youtube"
GALAXY = "com.sec.android.app.samsungapps"
FEED = "com.samsung.android.dynamiclock"


class SuBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.script = self.root / "fake-adb"
        shutil.copy(Path(__file__).with_name("fake_adb.py"), self.script)
        self.script.chmod(0o755)
        self.state_path = self.root / "fake-state.json"
        packages = list(core_uad()) + ["com.example.keep", "com.samsung.android.spay", VIVO]
        downloaded = ["com.netflix.mediaclient", "com.example.notes"]
        self.state = {
            "serial": "FAKE123",
            "installed": packages,
            "system": [name for name in packages if name not in downloaded],
            "downloaded": downloaded,
            "disabled": [], "hidden": [], "revoked": [], "appops": {}, "buckets": {},
            "settings": {"wifi_scan_always_enabled": "1", "ble_scan_always_enabled": "1"},
            "uptime": 900.0,
            "webview": "com.google.android.webview",
            "input_method": "com.google.android.inputmethod.latin/com.android.inputmethod.latin.LatinIME",
            "dialer": "com.google.android.dialer",
            "sms": "com.google.android.apps.messaging",
        }
        self.previous_fake = os.environ.get("FAKE_ADB_STATE")
        os.environ["FAKE_ADB_STATE"] = str(self.state_path)
        self.adb = Adb(str(self.script), "FAKE123")
        self.session = Session.create(self.root / "sessions")

    def tearDown(self):
        if self.previous_fake is None:
            os.environ.pop("FAKE_ADB_STATE", None)
        else:
            os.environ["FAKE_ADB_STATE"] = self.previous_fake
        self.tmp.cleanup()

    def write_state(self, **extra):
        self.state.update(extra)
        self.state_path.write_text(json.dumps(self.state), encoding="utf-8")

    def live(self) -> dict:
        return json.loads(self.state_path.read_text(encoding="utf-8"))

    def scan_and_plan(self):
        scan = scan_phone(self.adb, self.session.directory, Job("scan"))
        uad = core_uad()
        plan = build_plan(scan, uad, {"count": len(uad), "source": "test"})
        items = items_by_id(plan)
        by_pkg = {item["pkg"]: item for item in items.values() if item.get("pkg")}
        return scan, plan, items, by_pkg


class EligibilityTests(SuBase):
    def test_only_preinstalled_disable_or_remove_items_are_eligible(self):
        self.write_state()
        _scan, _plan, items, by_pkg = self.scan_and_plan()
        self.assertTrue(by_pkg[VIVO]["su_eligible"], "vivo app store")
        self.assertEqual(by_pkg[VIVO]["action"], "disable")
        self.assertTrue(by_pkg[YOUTUBE]["su_eligible"], "YouTube")
        self.assertTrue(by_pkg[FEED]["su_eligible"])
        self.assertFalse(by_pkg["com.netflix.mediaclient"]["su_eligible"], "downloaded app")
        self.assertFalse(by_pkg[GALAXY]["su_eligible"], "mute-only store")
        for item in items.values():
            if item["kind"] in {"setting", "optimize", "restrict"}:
                self.assertFalse(item.get("su_eligible"), item["id"])


class SuFallbackTests(SuBase):
    def apply(self, plan, scan, by_pkg, packages, su_packages=()):
        ids = [by_pkg[p]["id"] for p in packages]
        su_ids = [by_pkg[p]["id"] for p in su_packages]
        return apply_selection(self.adb, self.session, plan, scan, ids, "restrict", Job("apply"), su_ids)

    def test_su_disables_when_normal_disable_is_refused_and_user_opted_in(self):
        self.write_state(root=True, refuse_disable=[VIVO])
        scan, plan, _items, by_pkg = self.scan_and_plan()
        summary = self.apply(plan, scan, by_pkg, [VIVO], [VIVO])
        row = summary["results"][0]
        self.assertEqual(row["status"], "disabled")
        self.assertEqual(row["via"], "su")
        self.assertEqual(summary["counts"]["su_disabled"], 1)
        live = self.live()
        self.assertIn(VIVO, live["disabled"])
        self.assertIn(VIVO, live["installed"], "disabled, not uninstalled")
        calls = live["su_calls"]
        self.assertTrue(any("pm disable-user --user 0 " + VIVO in call for call in calls))
        self.assertFalse(any("uninstall" in call for call in calls))
        # The restore command for it is saved, quoted for the rollback files, and runs through su.
        undo = [entry for entry in self.session.undo if entry.get("su")]
        self.assertEqual(len(undo), 1)
        self.assertEqual(undo[0]["undo_shell"], [f"su -c 'pm enable --user 0 {VIVO}'"])
        rollback = (self.session.directory / "rollback.sh").read_text(encoding="utf-8")
        self.assertIn(f'shell "su -c \'pm enable --user 0 {VIVO}\'"', rollback)
        bat = (self.session.directory / "rollback.bat").read_text(encoding="utf-8")
        self.assertIn(f'shell "su -c \'pm enable --user 0 {VIVO}\'"', bat)

    def test_undo_re_enables_through_su(self):
        self.write_state(root=True, refuse_disable=[VIVO])
        scan, plan, _items, by_pkg = self.scan_and_plan()
        self.apply(plan, scan, by_pkg, [VIVO], [VIVO])
        self.assertIn(VIVO, self.live()["disabled"])
        undo = undo_all(self.adb, self.session, Job("undo"))
        self.assertEqual(undo["counts"]["failed"], 0, undo)
        self.assertNotIn(VIVO, self.live()["disabled"])

    def test_su_is_not_used_without_opt_in(self):
        self.write_state(root=True, refuse_disable=[VIVO])
        scan, plan, _items, by_pkg = self.scan_and_plan()
        summary = self.apply(plan, scan, by_pkg, [VIVO], su_packages=[])
        self.assertNotIn("via", summary["results"][0])
        self.assertNotEqual(summary["results"][0]["status"], "disabled")
        self.assertNotIn("su_calls", self.live(), "su must not even be probed")

    def test_su_opt_in_for_one_app_does_not_cover_another(self):
        self.write_state(root=True, refuse_disable=[VIVO, YOUTUBE])
        scan, plan, _items, by_pkg = self.scan_and_plan()
        summary = self.apply(plan, scan, by_pkg, [VIVO, YOUTUBE], su_packages=[VIVO])
        live = self.live()
        self.assertIn(VIVO, live["disabled"])
        self.assertNotIn(YOUTUBE, live["disabled"])
        self.assertFalse(any(YOUTUBE in call for call in live["su_calls"]))
        self.assertEqual(summary["counts"]["su_disabled"], 1)

    def test_su_never_uninstalls_even_when_everything_else_is_refused(self):
        self.write_state(root=True, refuse_disable=[YOUTUBE], refuse_uninstall=[YOUTUBE])
        scan, plan, _items, by_pkg = self.scan_and_plan()
        self.assertEqual(by_pkg[YOUTUBE]["action"], "uninstall")
        summary = self.apply(plan, scan, by_pkg, [YOUTUBE], [YOUTUBE])
        self.assertEqual(summary["results"][0]["status"], "disabled")
        live = self.live()
        self.assertIn(YOUTUBE, live["installed"])
        self.assertIn(YOUTUBE, live["disabled"])
        self.assertTrue(live["su_calls"])
        for call in live["su_calls"]:
            self.assertNotIn("uninstall", call)
            self.assertNotIn("install-existing", call)

    def test_su_is_not_touched_when_the_normal_uninstall_works(self):
        self.write_state(root=True)
        scan, plan, _items, by_pkg = self.scan_and_plan()
        summary = self.apply(plan, scan, by_pkg, [YOUTUBE], [YOUTUBE])
        self.assertEqual(summary["results"][0]["status"], "removed")
        self.assertNotIn("su_calls", self.live())

    def test_without_root_it_falls_back_to_the_normal_ladder_and_probes_once(self):
        self.write_state(root=False, refuse_disable=[VIVO, YOUTUBE])
        scan, plan, _items, by_pkg = self.scan_and_plan()
        summary = self.apply(plan, scan, by_pkg, [VIVO, YOUTUBE], [VIVO, YOUTUBE])
        by_name = {row["pkg"]: row for row in summary["results"]}
        self.assertNotEqual(by_name[VIVO]["status"], "disabled")
        self.assertIn("su is not available", by_name[VIVO]["detail"])
        self.assertEqual(by_name[VIVO]["status"], "muted", "store still gets the existing mute fallback")
        self.assertEqual(len(self.live()["su_calls"]), 2, "one probe per su style, not one per app")
        self.assertEqual(summary["counts"].get("su_disabled", 0), 0)

    def test_su_uid_calling_style_is_supported(self):
        self.write_state(root=True, su_style="uid", refuse_disable=[VIVO])
        scan, plan, _items, by_pkg = self.scan_and_plan()
        summary = self.apply(plan, scan, by_pkg, [VIVO], [VIVO])
        self.assertEqual(summary["results"][0]["via"], "su")
        self.assertIn(f"su 0 pm disable-user --user 0 {VIVO}", self.live()["su_calls"])
        undo = undo_all(self.adb, self.session, Job("undo"))
        self.assertEqual(undo["counts"]["failed"], 0, undo)
        self.assertNotIn(VIVO, self.live()["disabled"])

    def test_ids_that_were_not_selected_or_not_eligible_are_ignored(self):
        self.write_state(root=True, refuse_disable=[VIVO])
        scan, plan, _items, by_pkg = self.scan_and_plan()
        ids = [by_pkg[FEED]["id"]]
        summary = apply_selection(self.adb, self.session, plan, scan, ids, "restrict", Job("apply"),
                                  [by_pkg[VIVO]["id"], by_pkg["com.netflix.mediaclient"]["id"]])
        self.assertEqual(summary["su_ids"], [])
        self.assertNotIn("su_calls", self.live())

    def test_su_module_has_no_uninstall_helper(self):
        from debloater import su
        public = [name for name in dir(su.SuAccess) if not name.startswith("_")]
        self.assertEqual(sorted(public), ["available", "disable", "enable_command", "wants"])
        with self.assertRaises(ValueError):
            su.SuAccess(self.adb).disable("com.x; pm uninstall com.android.vending")


class SuApiAndCliTests(SuBase):
    def test_api_rejects_su_for_ineligible_or_unselected_items(self):
        import threading
        from urllib.error import HTTPError
        from urllib.request import Request, urlopen

        from debloater.app import DebloaterServer, Handler
        from debloater.work import AppState

        self.write_state(root=True)
        previous_home = os.environ.get("DEBLOATER_HOME")
        os.environ["DEBLOATER_HOME"] = str(self.root / "home")
        self.addCleanup(lambda: os.environ.pop("DEBLOATER_HOME", None) if previous_home is None
                        else os.environ.__setitem__("DEBLOATER_HOME", previous_home))
        scan, plan, _items, by_pkg = self.scan_and_plan()
        state = AppState()
        state.adb_path = str(self.script)
        state.serial = "FAKE123"
        state.scan, state.plan, state.phase = scan, plan, "scanned"
        server = DebloaterServer(("127.0.0.1", 0), Handler, state, "t", False)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(lambda: (server.shutdown(), server.server_close(), thread.join(timeout=3)))

        def post(data):
            request = Request(f"http://127.0.0.1:{server.port}/api/apply", method="POST",
                              data=json.dumps(data).encode(), headers={"X-Debloater-Token": "t"})
            try:
                with urlopen(request, timeout=10) as response:
                    return response.status, json.loads(response.read())
            except HTTPError as exc:
                body = json.loads(exc.read())
                exc.close()
                return exc.code, body

        vivo, netflix, feed = (by_pkg[VIVO]["id"], by_pkg["com.netflix.mediaclient"]["id"], by_pkg[FEED]["id"])
        code, body = post({"ids": [feed], "su_ids": [netflix]})
        self.assertEqual(code, 400)
        self.assertIn("selected", body["error"])
        code, body = post({"ids": [netflix], "su_ids": [netflix]})
        self.assertEqual(code, 400)
        self.assertIn("not available", body["error"])
        code, body = post({"ids": [feed], "su_ids": "A1"})
        self.assertEqual(code, 400)
        self.assertEqual(state.phase, "scanned", "a rejected request must not start applying")
        code, body = post({"ids": [vivo], "su_ids": [vivo]})
        self.assertEqual(code, 200, body)

    def test_headless_su_for_flag(self):
        spec = importlib.util.spec_from_file_location("debloater_headless", ROOT / "headless" / "debloater_headless.py")
        cli = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cli)
        uad = core_uad()
        meta = {"count": len(uad), "source": "test", "updated": "", "error": "", "url": ""}
        self.write_state(root=True, refuse_disable=[VIVO])

        def run(*args):
            out, err = io.StringIO(), io.StringIO()
            with mock.patch.dict(os.environ, {"DEBLOATER_HOME": str(self.root / "home")}), \
                    mock.patch.object(cli, "load_uad", lambda *a, **k: (uad, meta)), \
                    contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = cli.main(["--adb", str(self.script), *args])
            return code, out.getvalue(), err.getvalue()

        # Find the item ids through the same plan the CLI builds.
        _scan, _plan, _items, by_pkg = self.scan_and_plan()
        vivo_id, netflix_id = by_pkg[VIVO]["id"], by_pkg["com.netflix.mediaclient"]["id"]

        code, _out, err = run("--select", f"{vivo_id}", "--su-for", "com.example.keep", "--yes",
                              "--no-restart", "--no-report")
        self.assertEqual(code, 2)
        self.assertIn("not selected", err)
        self.assertNotIn(VIVO, self.live()["disabled"])

        code, _out, err = run("--select", netflix_id, "--su-for", "com.netflix.mediaclient", "--yes",
                              "--no-restart", "--no-report")
        self.assertEqual(code, 2)
        self.assertIn("Not eligible", err)

        code, out, err = run("--select", vivo_id, "--su-for", VIVO, "--yes", "--no-restart", "--no-report")
        self.assertEqual(code, 0, out + err)
        self.assertIn(VIVO, self.live()["disabled"])
        self.assertIn("su fallback", out)


if __name__ == "__main__":
    unittest.main()
