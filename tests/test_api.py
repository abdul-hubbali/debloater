"""HTTP API tests: the local server, its token guard and the demo mode."""

from __future__ import annotations

import json
import os
import shutil
import tempfile
import threading
import time
import unittest
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from debloater.app import DebloaterServer, Handler
from debloater.work import AppState

from .factory import core_uad


class ServerCase(unittest.TestCase):
    demo = False

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.previous_home = os.environ.get("DEBLOATER_HOME")
        os.environ["DEBLOATER_HOME"] = str(self.root / "home")
        self.previous_fake = os.environ.get("FAKE_ADB_STATE")

        if not self.demo:
            self.script = self.root / "fake-adb"
            shutil.copy(Path(__file__).with_name("fake_adb.py"), self.script)
            self.script.chmod(0o755)
            self.state_path = self.root / "fake-state.json"
            packages = list(core_uad()) + ["com.example.keep", "com.unknown.package"]
            downloaded = ["com.netflix.mediaclient", "com.example.notes"]
            self.adb_state = {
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
                "input_method": "com.google.android.input_method/.LatinIME",
                "dialer": "com.google.android.dialer",
                "sms": "com.google.android.apps.messaging",
            }
            self.state_path.write_text(json.dumps(self.adb_state), encoding="utf-8")
            os.environ["FAKE_ADB_STATE"] = str(self.state_path)

        self.state = AppState(demo=self.demo)
        self.server = DebloaterServer(("127.0.0.1", 0), Handler, self.state, "test-token", self.demo)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base = f"http://127.0.0.1:{self.server.port}"

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=3)
        if self.previous_home is None:
            os.environ.pop("DEBLOATER_HOME", None)
        else:
            os.environ["DEBLOATER_HOME"] = self.previous_home
        if self.previous_fake is None:
            os.environ.pop("FAKE_ADB_STATE", None)
        else:
            os.environ["FAKE_ADB_STATE"] = self.previous_fake
        self.tmp.cleanup()

    def call(self, path: str, method: str = "GET", data=None, token: str = "test-token"):
        body = json.dumps(data).encode("utf-8") if data is not None else None
        request = Request(
            self.base + path,
            data=body,
            method=method,
            headers={"X-Debloater-Token": token, "Content-Type": "application/json"},
        )
        with urlopen(request, timeout=20) as response:
            return response.status, json.loads(response.read().decode("utf-8"))

    def expect_http_error(self, path: str, method: str = "GET", data=None, token: str = "test-token") -> int:
        try:
            self.call(path, method, data, token)
        except HTTPError as exc:
            code = exc.code
            exc.close()
            return code
        self.fail(f"{method} {path} should have failed")

    def wait_for_phase(self, phase: str, timeout: float = 20.0) -> dict:
        deadline = time.time() + timeout
        while time.time() < deadline:
            state = self.call("/api/state")[1]
            if state["phase"] == phase:
                return state
            job = state.get("job")
            if job and job["status"] == "error":
                self.fail(job.get("error") or "job failed")
            time.sleep(0.1)
        self.fail(f"phase {phase} was not reached")

    def wait_for_job(self, job_id: str, timeout: float = 20.0) -> dict:
        deadline = time.time() + timeout
        while time.time() < deadline:
            job = self.call(f"/api/job?id={job_id}")[1]
            if job["status"] in {"done", "error"}:
                return job
            time.sleep(0.1)
        self.fail("job did not finish")


class ApiGuardTests(ServerCase):
    def test_token_is_required(self):
        self.assertEqual(self.expect_http_error("/api/state", token="wrong"), 401)

    def test_health_needs_no_token(self):
        request = Request(self.base + "/api/health")
        with urlopen(request, timeout=10) as response:
            data = json.loads(response.read().decode("utf-8"))
        self.assertTrue(data["ok"])

    def test_path_traversal_download_is_refused(self):
        self.assertEqual(self.expect_http_error("/api/download/..%2F..%2Fetc%2Fpasswd"), 404)


class DemoApiTests(ServerCase):
    demo = True

    def test_demo_scan_and_read_only_apply(self):
        state = self.call("/api/state")[1]
        self.assertTrue(state["demo"])
        self.assertEqual(state["phase"], "connected")
        self.assertEqual(state["serial"], "DEMO")

        job = self.call("/api/scan", "POST", {})[1]["job"]
        finished = self.wait_for_job(job["id"])
        self.assertEqual(finished["status"], "done")
        state = self.wait_for_phase("scanned")
        self.assertTrue(state["plan"]["demo"])
        packages = [
            item["pkg"]
            for section in state["plan"]["sections"]
            for group in section["groups"]
            for item in group["items"]
            if item.get("pkg")
        ]
        self.assertIn("com.samsung.android.dynamiclock", packages)
        self.assertIn("com.sec.android.app.samsungapps", packages)  # muted, still offered
        self.assertNotIn("com.sec.android.app.launcher", packages)

        self.assertEqual(self.expect_http_error("/api/apply", "POST", {"ids": ["R1"]}), 400)
        self.assertEqual(self.call("/api/state")[1]["phase"], "scanned")

class FullApiTests(ServerCase):
    def test_detect_scan_apply_report_undo(self):
        status, data = self.call("/api/detect", "POST", {"path": str(self.script)})
        self.assertEqual(status, 200)
        self.assertTrue(data["version"])
        state = data["state"]
        self.assertEqual(state["serial"], "FAKE123")
        selected = [device for device in state["devices"] if device["selected"]]
        self.assertEqual(len(selected), 1)
        self.assertEqual(selected[0]["serial"], "FAKE123")

        self.call("/api/connect", "POST", {"serial": "FAKE123"})
        self.assertEqual(self.call("/api/state")[1]["serial"], "FAKE123")
        scan_job = self.call("/api/scan", "POST", {})[1]["job"]
        self.assertEqual(self.wait_for_job(scan_job["id"])["status"], "done")
        state = self.wait_for_phase("scanned")
        all_items = [
            item
            for section in state["plan"]["sections"]
            for group in section["groups"]
            for item in group["items"]
        ]
        feed = [item for item in all_items if item.get("pkg") == "com.samsung.android.dynamiclock"]
        self.assertTrue(feed)
        self.assertEqual(feed[0]["action"], "uninstall")

        ids = [item["id"] for item in feed]
        self.assertTrue(ids)
        apply_job = self.call("/api/apply", "POST", {"ids": ids, "policy": "restrict"})[1]["job"]
        self.assertEqual(self.wait_for_job(apply_job["id"])["status"], "done")
        state = self.wait_for_phase("applied")
        self.assertEqual(state["apply_summary"]["counts"]["removed"], 1)

        restart_job = self.call("/api/restart", "POST", {})[1]["job"]
        self.assertEqual(self.wait_for_job(restart_job["id"])["status"], "done")
        self.wait_for_phase("restarted")

        report_job = self.call("/api/report", "POST", {"min_uptime": 0})[1]["job"]
        self.assertEqual(self.wait_for_job(report_job["id"])["status"], "done")
        state = self.wait_for_phase("reported")
        self.assertTrue(state["report"]["rows"])
        self.assertIn("report.md", state["files"])

        undo_job = self.call("/api/undo", "POST", {})[1]["job"]
        self.assertEqual(self.wait_for_job(undo_job["id"])["status"], "done")
        state = self.wait_for_phase("undone")
        self.assertGreaterEqual(state["undo_summary"]["counts"]["restored"], 1)
        live = json.loads(self.state_path.read_text(encoding="utf-8"))
        self.assertIn("com.samsung.android.dynamiclock", live["installed"])


if __name__ == "__main__":
    unittest.main()
