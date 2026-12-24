"""Dexopt is an optional last step that only exists after the report."""

from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import os
from pathlib import Path
from unittest import mock

from debloater.apply import apply_selection
from debloater.finish import collect_after, restart_phone
from debloater.optimize import OptimizeError, run_optimize
from debloater.work import Job

from . import test_api
from .factory import core_uad
from .test_su import SuBase

ROOT = Path(__file__).resolve().parent.parent
FEED = "com.samsung.android.dynamiclock"


class OptimizeStepTests(SuBase):
    def apply_and_report(self):
        scan, plan, _items, by_pkg = self.scan_and_plan()
        summary = apply_selection(self.adb, self.session, plan, scan, [by_pkg[FEED]["id"]],
                                  "restrict", Job("apply"))
        restart_phone(self.adb, self.session, scan, summary, Job("restart"))
        report = collect_after(self.adb, self.session, scan, plan, summary, Job("report"),
                               min_uptime=0, restarted=True)
        return scan, plan, summary, report

    def test_nothing_is_optimized_until_asked_and_review_has_no_optimize_item(self):
        self.write_state()
        scan, plan, _summary, report = self.apply_and_report()
        self.assertNotIn("optimize", [section["key"] for section in plan["sections"]])
        self.assertEqual(self.live().get("dexopt_runs", 0), 0, "apply/restart/report must not run dexopt")
        self.assertFalse((self.session.directory / "optimize.json").exists())
        self.assertNotIn("Optimization", (self.session.directory / "report.md").read_text(encoding="utf-8"))
        self.assertFalse(any("launch time" in row["measure"] for row in report["rows"]))

    def test_optimize_after_report_measures_and_extends_report(self):
        self.write_state()
        scan, _plan, summary, report = self.apply_and_report()
        before_report = (self.session.directory / "report.md").read_text(encoding="utf-8")
        result = run_optimize(self.adb, self.session, scan, summary, report, Job("optimize"))
        self.assertTrue(result["ok"])
        self.assertEqual(self.live()["dexopt_runs"], 1)
        self.assertTrue(result["launch_times"])
        removed = {entry["pkg"] for entry in summary["results"] if entry["status"] == "removed"}
        self.assertFalse(removed & {row["package"] for row in result["launch_times"]})
        for name in ("optimize.json", "benchmark_before.json", "benchmark_after.json", "dexopt_optimized.txt"):
            self.assertTrue((self.session.directory / name).exists(), name)
        after = (self.session.directory / "report.md").read_text(encoding="utf-8")
        self.assertTrue(after.startswith(before_report.rstrip()))
        self.assertIn("## Optimization (optional last step)", after)
        # No undo entry is created: there is nothing to restore.
        self.assertFalse(any(entry.get("action") == "optimize" for entry in self.session.undo))

    def test_old_phones_are_refused(self):
        self.write_state()
        scan, _plan, summary, report = self.apply_and_report()
        scan["device"]["sdk"] = 23
        with self.assertRaises(OptimizeError):
            run_optimize(self.adb, self.session, scan, summary, report, Job("optimize"))
        self.assertEqual(self.live().get("dexopt_runs", 0), 0)


class OptimizeApiTests(test_api.ServerCase):
    def to_phase(self, phase):
        self.call("/api/detect", "POST", {"path": str(self.script)})
        self.call("/api/connect", "POST", {"serial": "FAKE123"})
        job = self.call("/api/scan", "POST", {})[1]["job"]
        self.wait_for_job(job["id"])
        state = self.wait_for_phase("scanned")
        feed = [item["id"] for section in state["plan"]["sections"] for group in section["groups"]
                for item in group["items"] if item.get("pkg") == FEED]
        self.wait_for_job(self.call("/api/apply", "POST", {"ids": feed, "policy": "restrict"})[1]["job"]["id"])
        self.wait_for_phase("applied")
        if phase == "applied":
            return
        self.wait_for_job(self.call("/api/restart", "POST", {})[1]["job"]["id"])
        self.wait_for_job(self.call("/api/report", "POST", {"min_uptime": 0})[1]["job"]["id"])
        self.wait_for_phase("reported")

    def test_optimize_is_only_allowed_after_the_report_and_only_once(self):
        self.to_phase("applied")
        self.assertEqual(self.expect_http_error("/api/optimize", "POST", {}), 400)
        self.to_phase_report_only()
        job = self.call("/api/optimize", "POST", {})[1]["job"]
        done = self.wait_for_job(job["id"], timeout=60)
        self.assertEqual(done["status"], "done", done)
        state = self.call("/api/state")[1]
        self.assertEqual(state["phase"], "reported")
        self.assertTrue(state["optimize_summary"]["ok"])
        self.assertTrue(state["report"]["optimize"]["ok"])
        self.assertIn("optimize.json", state["files"])
        self.assertEqual(self.expect_http_error("/api/optimize", "POST", {}), 400)
        live = json.loads(self.state_path.read_text(encoding="utf-8"))
        self.assertEqual(live["dexopt_runs"], 1)

    def to_phase_report_only(self):
        self.wait_for_job(self.call("/api/restart", "POST", {})[1]["job"]["id"])
        self.wait_for_job(self.call("/api/report", "POST", {"min_uptime": 0})[1]["job"]["id"])
        self.wait_for_phase("reported")


class OptimizeHeadlessTests(SuBase):
    def run_cli(self, *args):
        spec = importlib.util.spec_from_file_location("debloater_headless", ROOT / "headless" / "debloater_headless.py")
        cli = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cli)
        uad = core_uad()
        meta = {"count": len(uad), "source": "test", "updated": "", "error": "", "url": ""}
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.dict(os.environ, {"DEBLOATER_HOME": str(self.root / "home")}), \
                mock.patch.object(cli, "load_uad", lambda *a, **k: (uad, meta)), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(["--adb", str(self.script), *args])
        return code, out.getvalue(), err.getvalue()

    def test_headless_does_not_optimize_by_default(self):
        self.write_state()
        code, out, err = self.run_cli("--preset", "minimal", "--yes", "--restart", "--report", "--min-uptime", "0")
        self.assertIn(code, (0, 1), out + err)
        self.assertIn("Full report", out)
        self.assertEqual(self.live().get("dexopt_runs", 0), 0)

    def test_headless_optimize_flag_runs_it_after_the_report(self):
        self.write_state()
        code, out, err = self.run_cli("--preset", "minimal", "--yes", "--restart", "--optimize", "--min-uptime", "0")
        self.assertIn(code, (0, 1), out + err)
        self.assertLess(out.index("Full report"), out.index("Optimization completed"))
        self.assertEqual(self.live()["dexopt_runs"], 1)
