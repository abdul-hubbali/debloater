"""Optional animation speed setting."""

from __future__ import annotations

import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path

from debloater.adb import Adb
from debloater.animations import KEYS, AnimationError, parse_scale, read_scales, set_scales
from debloater.undo import undo_all
from debloater.work import Job, Session


class AnimationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.script = root / "fake-adb"
        shutil.copy(Path(__file__).with_name("fake_adb.py"), self.script)
        self.script.chmod(0o755)
        self.state_path = root / "state.json"
        self.state_path.write_text(json.dumps({
            "serial": "FAKE123", "installed": [], "system": [], "downloaded": [],
            "disabled": [], "hidden": [], "revoked": [], "appops": {}, "buckets": {},
            "settings": {"window_animation_scale": "1.0", "transition_animation_scale": "1.0"},
        }))
        self.previous = os.environ.get("FAKE_ADB_STATE")
        os.environ["FAKE_ADB_STATE"] = str(self.state_path)
        self.adb = Adb(str(self.script), "FAKE123")
        self.session = Session.create(root / "sessions")

    def tearDown(self):
        if self.previous is None:
            os.environ.pop("FAKE_ADB_STATE", None)
        else:
            os.environ["FAKE_ADB_STATE"] = self.previous
        self.tmp.cleanup()

    def live(self):
        return json.loads(self.state_path.read_text())["settings"]

    def test_validation(self):
        self.assertEqual(parse_scale("0.5"), 0.5)
        self.assertEqual(parse_scale(0), 0.0)
        for bad in ("fast", None, -1, 11, float("nan"), "1; reboot"):
            with self.assertRaises(AnimationError):
                parse_scale(bad)

    def test_read_reports_unset_keys_as_none(self):
        values = read_scales(self.adb)
        self.assertEqual(values["window_animation_scale"], "1.0")
        self.assertIsNone(values["animator_duration_scale"])

    def test_sets_all_three_and_undo_restores_exactly(self):
        result = set_scales(self.adb, self.session, 0.5)
        self.assertEqual(result["scale"], 0.5)
        live = self.live()
        for key in KEYS:
            self.assertEqual(live[key], "0.5")
        undo = undo_all(self.adb, self.session, Job("undo"))
        self.assertEqual(undo["counts"]["failed"], 0, undo)
        live = self.live()
        self.assertEqual(live["window_animation_scale"], "1.0")
        self.assertEqual(live["transition_animation_scale"], "1.0")
        self.assertNotIn("animator_duration_scale", live, "a key that was unset becomes unset again")

    def test_off_is_written_as_zero(self):
        set_scales(self.adb, self.session, 0)
        self.assertEqual(self.live()["window_animation_scale"], "0")


if __name__ == "__main__":
    unittest.main()


class AnimationApiTests(AnimationTests):
    def test_api_read_set_and_reject(self):
        import threading
        from urllib.error import HTTPError
        from urllib.request import Request, urlopen

        from debloater.app import DebloaterServer, Handler
        from debloater.work import AppState

        previous_home = os.environ.get("DEBLOATER_HOME")
        os.environ["DEBLOATER_HOME"] = str(Path(self.tmp.name) / "home")
        self.addCleanup(lambda: os.environ.pop("DEBLOATER_HOME", None) if previous_home is None
                        else os.environ.__setitem__("DEBLOATER_HOME", previous_home))
        state = AppState(self.session)
        state.adb_path, state.serial = str(self.script), "FAKE123"
        server = DebloaterServer(("127.0.0.1", 0), Handler, state, "t", False)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(lambda: (server.shutdown(), server.server_close(), thread.join(timeout=3)))

        def post(path, data):
            request = Request(f"http://127.0.0.1:{server.port}{path}", method="POST",
                              data=json.dumps(data).encode(), headers={"X-Debloater-Token": "t"})
            try:
                with urlopen(request, timeout=10) as response:
                    return response.status, json.loads(response.read())
            except HTTPError as exc:
                body = json.loads(exc.read())
                exc.close()
                return exc.code, body

        code, body = post("/api/animation-read", {})
        self.assertEqual(code, 200, body)
        self.assertEqual(body["values"]["window_animation_scale"], "1.0")
        code, body = post("/api/animation", {"scale": 0.5})
        self.assertEqual(code, 200, body)
        self.assertEqual(self.live()["animator_duration_scale"], "0.5")
        code, body = post("/api/animation", {"scale": "abc"})
        self.assertEqual(code, 400)
        code, body = post("/api/animation", {})
        self.assertEqual(code, 400)
