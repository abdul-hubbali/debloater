"""Optional last step: let Android optimize apps now (bg-dexopt-job).

This is deliberately separate from the review/apply flow. It runs only after the
report exists, changes nothing that needs undoing, and measures launch times of a
couple of apps before and after.
"""

from __future__ import annotations

import re
import statistics
from datetime import datetime

from .adb import Adb
from .parsers import parse_dexopt_status
from .work import Job, Session

MIN_SDK = 24


class OptimizeError(RuntimeError):
    pass


BENCHMARK_PREFERENCE = [
    "com.android.chrome", "com.google.android.youtube", "com.google.android.apps.maps",
    "com.google.android.apps.photos", "com.google.android.gm", "com.google.android.dialer",
    "com.android.settings", "com.google.android.deskclock",
]


def _resolve_launch(adb: Adb, package: str) -> str | None:
    result = adb.shell(
        "cmd", "package", "resolve-activity", "--brief",
        "-a", "android.intent.action.MAIN", "-c", "android.intent.category.LAUNCHER",
        package, timeout=25,
    )
    text = result.stdout.strip()
    if not text or "ResolverActivity" in text or "No activity" in text:
        return None
    for line in text.splitlines():
        line = line.strip()
        if "/" in line and " " not in line:
            component = line
            if component.startswith(package + "/"):
                return component
    return None


def _launch_time(adb: Adb, component: str) -> float | None:
    result = adb.shell("am", "start", "-W", "-n", component, timeout=60)
    text = result.stdout + "\n" + result.stderr
    match = None
    for match in re.finditer(r"TotalTime:\s*([0-9]+)", text):
        pass
    if match:
        return int(match.group(1)) / 1000
    return None


def _benchmark(adb: Adb, scan: dict, excluded: set[str], job: Job) -> dict:
    installed = set(scan.get("packages", {}))
    protected = set(scan.get("protected", {}))
    picks: list[str] = []
    for package in BENCHMARK_PREFERENCE:
        if package in installed and package not in protected and package not in excluded:
            picks.append(package)
        if len(picks) == 2:
            break
    if not picks:
        for package in sorted(installed):
            if package in protected or package in excluded:
                continue
            if package.startswith(("com.android.", "com.google.android.")):
                picks.append(package)
            if len(picks) == 2:
                break
    results: dict[str, dict] = {}
    for package in picks:
        component = _resolve_launch(adb, package)
        if not component:
            continue
        adb.shell("am", "force-stop", package, timeout=20)
        times: list[float] = []
        for _ in range(5):
            value = _launch_time(adb, component)
            if value is not None:
                times.append(value)
        if times:
            results[package] = {
                "component": component,
                "median_s": round(statistics.median(times), 3),
                "runs_s": [round(value, 3) for value in times],
            }
    return results




def _disconnected(text: str) -> bool:
    lowered = text.lower()
    return any(marker in lowered for marker in (
        "device offline", "no devices/emulators found", "device not found",
        "error: closed", "connection reset", "adb: device",
    ))


def run_optimize(adb: Adb, session: Session, scan: dict, apply_summary: dict | None,
                 report: dict | None, job: Job) -> dict:
    sdk = int(scan.get("device", {}).get("sdk") or 0)
    if sdk < MIN_SDK:
        raise OptimizeError("Optimizing apps needs Android 7 (SDK 24) or newer.")
    started = datetime.now().astimezone().isoformat(timespec="seconds")
    # Apps that were removed, disabled or hidden cannot be launched for the timing test.
    gone = {entry["pkg"] for entry in (apply_summary or {}).get("results", [])
            if entry.get("status") in {"removed", "disabled", "hidden"}}

    job.log("Measuring app launch times before optimization", 10)
    before = _benchmark(adb, scan, gone, job)
    session.write_json("benchmark_before.json", before)

    job.log("Running Android's bg-dexopt-job (this can take 5–20 minutes)", 20)
    result = adb.shell("cmd", "package", "bg-dexopt-job", timeout=1800)
    text = (result.output or "").strip()
    if _disconnected(text):
        raise OptimizeError("The phone disconnected while optimizing apps. Reconnect it and try again.")
    ok = result.ok and "unknown" not in text.lower()
    session.append_log("cmd package bg-dexopt-job", "optimize", "Success" if ok else "Failed", text[:300])

    job.log("Measuring app launch times after optimization", 80)
    after = _benchmark(adb, scan, gone, job)
    session.write_json("benchmark_after.json", after)

    dexopt_raw = adb.shell("dumpsys", "package", "dexopt", timeout=90).stdout
    session.save_raw("dexopt_optimized.txt", dexopt_raw)

    launches = [
        {"package": package, "before_s": values["median_s"], "after_s": after[package]["median_s"],
         "change_s": round(after[package]["median_s"] - values["median_s"], 3)}
        for package, values in before.items() if package in after
    ]
    summary = {
        "started_at": started,
        "finished_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "ok": ok,
        "detail": text[:300] if text else ("Completed" if ok else "bg-dexopt-job is not available on this phone"),
        "launch_times": launches,
        "dexopt_before": (report or {}).get("dexopt_after", {}),
        "dexopt_after": parse_dexopt_status(dexopt_raw),
    }
    session.write_json("optimize.json", summary)
    append_to_report(session, summary)
    job.log("Optimization finished" if ok else "Optimization did not run", 95)
    return summary


def append_to_report(session: Session, summary: dict) -> None:
    """Add an Optimization section to report.md (the report itself stays as it was)."""
    path = session.directory / "report.md"
    if not path.exists():
        return
    lines = ["", "## Optimization (optional last step)", ""]
    lines.append("Result: " + ("completed" if summary.get("ok") else "did not run") + f" ({summary.get('detail', '')})")
    if summary.get("launch_times"):
        lines += ["", "| App | Launch before | Launch after | Change |", "|---|---|---|---|"]
        for row in summary["launch_times"]:
            lines.append(f"| {row['package']} | {row['before_s']:.3f} s | {row['after_s']:.3f} s | {row['change_s']:+.3f} s |")
        lines.append("")
        lines.append("Launch timings are a median of five runs for a sample of apps, not a guarantee for every app.")
    if summary.get("dexopt_before") or summary.get("dexopt_after"):
        lines.append(f"\nDexopt status before: {summary.get('dexopt_before')}")
        lines.append(f"Dexopt status after: {summary.get('dexopt_after')}")
    lines.append("")
    with path.open("a", encoding="utf-8", newline="\n") as handle:
        handle.write("\n".join(lines))
