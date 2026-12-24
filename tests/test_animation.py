"""Animation speed: one slider value drives all three Android animation scales."""

from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import os
import threading
import unittest
from pathlib import Path
from unittest import mock
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from debloater.apply import ApplyError, apply_selection
from debloater.app import DebloaterServer, Handler
from debloater.catalog import ANIMATION_KEYS
from debloater.undo import undo_all
from debloater.work import AppState, Job

from .factory import core_uad
from .test_su import SuBase

ROOT = Path(__file__).resolve().parent.parent


class AnimationBase(SuBase):
    def animation_item(self, plan) -> dict:
        found = [item for section in plan["sections"] for group in section["groups"]
                 for item in group["items"] if item.get("kind") == "animation"]
        self.assertEqual(len(found), 1)
        return found[0]

    def settings(self) -> dict:
        return self.live().get("settings", {})


class AnimationPlanTests(AnimationBase):
    def test_item_is_in_settings_never_preselected_and_reports_current_value(self):
        self.write_state()  # nothing set on the phone: Android's default is 1
        _scan, plan, _items, _by_pkg = self.scan_and_plan()
        item = self.animation_item(plan)
        section = next(s for s in plan["sections"] if any(i is item for g in s["groups"] for i in g["items"]))
        self.assertEqual(section["key"], "settings")
        self.assertEqual(item["level"], 0, "never pre-selected by the Minimal/Recommended presets")
        self.assertEqual((item["min"], item["max"]), (0.0, 2.0))
        self.assertEqual(item["current"], 1.0)
        self.assertEqual(item["suggested"], 0.5)

    def test_current_value_comes_from_the_phone(self):
        self.write_state(settings={**self.state["settings"], "window_animation_scale": "0.75"})
        _scan, plan, _items, _by_pkg = self.scan_and_plan()
        self.assertEqual(self.animation_item(plan)["current"], 0.75)


class AnimationApplyTests(AnimationBase):
    def run_apply(self, scale, ids=None):
        self.write_state(**({} if "settings" in self.state and self.state_path.exists() else {}))
        scan, plan, _items, _by_pkg = self.scan_and_plan()
        item = self.animation_item(plan)
        return apply_selection(self.adb, self.session, plan, scan, ids or [item["id"]],
                               "restrict", Job("apply"), None, scale), item

    def test_all_three_settings_are_changed_and_undo_restores_them(self):
        self.write_state(settings={**self.state["settings"], "window_animation_scale": "0.8",
                                   "transition_animation_scale": "1.5"})  # animator scale left unset
        summary, _item = self.run_apply(0.5)
        self.assertEqual(summary["counts"]["setting"], 1)
        self.assertEqual(summary["counts"]["failed"], 0, summary["results"])
        self.assertEqual(summary["animation_scale"], 0.5)
        for key in ANIMATION_KEYS:
            self.assertEqual(self.settings()[key], "0.5", key)
        undo = undo_all(self.adb, self.session, Job("undo"))
        self.assertEqual(undo["counts"]["failed"], 0, undo)
        self.assertEqual(self.settings()["window_animation_scale"], "0.8")
        self.assertEqual(self.settings()["transition_animation_scale"], "1.5")
        self.assertEqual(self.settings()["animator_duration_scale"], "1.0", "unset means Android's default of 1")
        rollback = (self.session.directory / "rollback.sh").read_text(encoding="utf-8")
        for key in ANIMATION_KEYS:
            self.assertIn(f"settings put global {key}", rollback)

    def test_undo_commands_are_saved_before_the_change(self):
        self.write_state()
        seen = []
        original = self.session.append_undo

        def spy(entry):
            seen.append(dict(self.settings()))
            original(entry)

        self.session.append_undo = spy
        self.run_apply(0.5)
        self.assertEqual(len(seen), 1)
        self.assertFalse(any(key in seen[0] and seen[0][key] == "0.5" for key in ANIMATION_KEYS))

    def test_zero_turns_animations_off_and_one_is_written_as_a_float(self):
        self.write_state()
        self.run_apply(0)
        for key in ANIMATION_KEYS:
            self.assertEqual(self.settings()[key], "0.0")
        self.session.undo.clear()
        self.run_apply(1)
        for key in ANIMATION_KEYS:
            self.assertEqual(self.settings()[key], "1.0")

    def test_slider_step_values_are_written_cleanly(self):
        self.write_state()
        self.run_apply(0.35000000000000003)
        self.assertEqual(self.settings()["window_animation_scale"], "0.35")

    def test_missing_or_out_of_range_values_are_rejected_before_anything_changes(self):
        self.write_state()
        scan, plan, _items, _by_pkg = self.scan_and_plan()
        item_id = self.animation_item(plan)["id"]
        for bad in (None, "fast", -0.1, 2.5, 10):
            with self.assertRaises(ApplyError, msg=repr(bad)):
                apply_selection(self.adb, self.session, plan, scan, [item_id], "restrict", Job("apply"),
                                None, bad)
        self.assertFalse(any(key in self.settings() for key in ANIMATION_KEYS))
        self.assertEqual(self.session.undo, [])

    def test_unselected_animation_leaves_the_settings_alone(self):
        self.write_state()
        scan, plan, _items, by_pkg = self.scan_and_plan()
        summary = apply_selection(self.adb, self.session, plan, scan, [by_pkg["com.samsung.android.dynamiclock"]["id"]],
                                  "restrict", Job("apply"), None, 0.5)
        self.assertIsNone(summary["animation_scale"])
        self.assertFalse(any(key in self.settings() for key in ANIMATION_KEYS))

    def test_a_setting_the_phone_refuses_is_reported_as_failed(self):
        self.write_state()
        scan, plan, _items, _by_pkg = self.scan_and_plan()
        item = self.animation_item(plan)
        real = self.adb.shell

        def refuse(*args, **kwargs):
            if args[:3] == ("settings", "put", "global") and args[3] == "transition_animation_scale":
                return type(real("echo"))([], 1, "", "Permission denied")
            return real(*args, **kwargs)

        with mock.patch.object(self.adb, "shell", refuse):
            summary = apply_selection(self.adb, self.session, plan, scan, [item["id"]], "restrict",
                                      Job("apply"), None, 0.5)
        self.assertEqual(summary["counts"]["failed"], 1)
        self.assertIn("transition_animation_scale", summary["failures"][0]["detail"])
        self.assertTrue(self.session.undo, "the undo entry was written before the attempt")


class AnimationApiAndCliTests(AnimationBase):
    def start_server(self):
        self.write_state()
        previous = os.environ.get("DEBLOATER_HOME")
        os.environ["DEBLOATER_HOME"] = str(self.root / "home")
        self.addCleanup(lambda: os.environ.pop("DEBLOATER_HOME", None) if previous is None
                        else os.environ.__setitem__("DEBLOATER_HOME", previous))
        scan, plan, _items, by_pkg = self.scan_and_plan()
        state = AppState()
        state.adb_path, state.serial = str(self.script), "FAKE123"
        state.scan, state.plan, state.phase = scan, plan, "scanned"
        server = DebloaterServer(("127.0.0.1", 0), Handler, state, "t", False)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(lambda: (server.shutdown(), server.server_close(), thread.join(timeout=3)))
        return server, state, plan, by_pkg

    def post(self, server, data):
        request = Request(f"http://127.0.0.1:{server.port}/api/apply", method="POST",
                          data=json.dumps(data).encode(), headers={"X-Debloater-Token": "t"})
        try:
            with urlopen(request, timeout=20) as response:
                return response.status, json.loads(response.read())
        except HTTPError as exc:
            body = json.loads(exc.read())
            exc.close()
            return exc.code, body

    def test_api_validates_the_slider_value(self):
        server, state, plan, _by_pkg = self.start_server()
        animation_id = self.animation_item(plan)["id"]
        for bad in ({}, {"animation_scale": "0.5"}, {"animation_scale": True},
                    {"animation_scale": -1}, {"animation_scale": 2.01}, {"animation_scale": None}):
            code, body = self.post(server, {"ids": [animation_id], **bad})
            self.assertEqual(code, 400, bad)
            self.assertIn("animation_scale", body["error"])
            self.assertEqual(state.phase, "scanned", "a rejected request must not start applying")
        self.assertFalse(any(key in self.settings() for key in ANIMATION_KEYS))

    def test_api_applies_the_slider_value(self):
        server, state, plan, _by_pkg = self.start_server()
        code, body = self.post(server, {"ids": [self.animation_item(plan)["id"]], "animation_scale": 0.5})
        self.assertEqual(code, 200, body)
        job_id = body["job"]["id"]
        import time
        for _ in range(100):
            if state.phase == "applied":
                break
            time.sleep(0.1)
        self.assertEqual(state.phase, "applied", state.jobs.current.as_dict())
        self.assertEqual(self.settings()["window_animation_scale"], "0.5")
        self.assertEqual(state.apply_summary["animation_scale"], 0.5)
        self.assertTrue(job_id)

    def test_api_ignores_a_stray_value_when_the_item_is_not_selected(self):
        server, state, plan, by_pkg = self.start_server()
        code, body = self.post(server, {"ids": [by_pkg["com.samsung.android.dynamiclock"]["id"]],
                                        "animation_scale": 99})
        self.assertEqual(code, 200, body)

    def cli(self):
        spec = importlib.util.spec_from_file_location("debloater_headless", ROOT / "headless" / "debloater_headless.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        uad = core_uad()
        meta = {"count": len(uad), "source": "test", "updated": "", "error": "", "url": ""}

        def run(*args):
            out, err = io.StringIO(), io.StringIO()
            with mock.patch.dict(os.environ, {"DEBLOATER_HOME": str(self.root / "home")}), \
                    mock.patch.object(module, "load_uad", lambda *a, **k: (uad, meta)), \
                    contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = module.main(["--adb", str(self.script), *args])
            return code, out.getvalue(), err.getvalue()

        return run

    def test_headless_animation_scale_flag(self):
        self.write_state()
        run = self.cli()
        code, _out, err = run("--animation-scale", "5", "--yes", "--no-restart", "--no-report")
        self.assertEqual(code, 2)
        self.assertIn("between", err)
        self.assertFalse(any(key in self.settings() for key in ANIMATION_KEYS))

        _scan, plan, _items, _by_pkg = self.scan_and_plan()
        code, _out, err = run("--select", self.animation_item(plan)["id"], "--yes", "--no-restart", "--no-report")
        self.assertEqual(code, 2, "selected without a value and no terminal to ask")
        self.assertIn("--animation-scale", err)

        code, out, err = run("--animation-scale", "0.5", "--yes", "--no-restart", "--no-report")
        self.assertEqual(code, 0, out + err)
        self.assertIn("Animation speed will be set to 0.5x", out)
        for key in ANIMATION_KEYS:
            self.assertEqual(self.settings()[key], "0.5")


if __name__ == "__main__":
    unittest.main()
