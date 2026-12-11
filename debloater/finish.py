"""Restart, verification and the measured before/after report."""

from __future__ import annotations

import time
from datetime import datetime

from .adb import Adb
from .catalog import BRAND_TIPS, GLANCE_PATHS
from .parsers import (
    parse_battery,
    parse_dexopt_status,
    parse_df,
    parse_diskstats,
    parse_meminfo,
    parse_package_list,
    parse_uptime,
)
from .utils import human_mb, write_text
from .work import Job, Session


class VerifyError(RuntimeError):
    pass


def _list(adb: Adb, *flags: str, timeout: float = 60) -> dict[str, str]:
    result = adb.shell("pm", "list", "packages", "--user", "0", *flags, timeout=timeout)
    return parse_package_list(result.stdout)


def restart_phone(adb: Adb, session: Session, scan: dict, apply_summary: dict | None,
                  job: Job) -> dict:
    job.log("Restarting the phone", 15)
    adb.shell("reboot", timeout=30)
    job.log("Waiting for the phone to reconnect", 30)
    if not adb.wait_for_device(timeout=240):
        raise VerifyError("The phone did not reconnect after the restart. Unlock it and reconnect the USB cable.")
    booted = False
    for attempt in range(90):
        value = adb.shell("getprop", "sys.boot_completed", timeout=20).stdout.strip()
        if value == "1":
            booted = True
            break
        if attempt % 5 == 0:
            job.log("Waiting for Android to finish booting", min(70, 30 + attempt))
        time.sleep(3)
    if not booted:
        raise VerifyError("Android did not finish booting within about five minutes. The undo files are still available.")

    job.log("Checking disabled apps after the restart", 75)
    retried: list[dict] = []
    if apply_summary:
        disabled = [entry for entry in apply_summary.get("results", []) if entry.get("status") in {"disabled", "hidden"}]
        for entry in disabled[:6]:
            package = entry["pkg"]
            if entry["status"] == "disabled":
                listed = _list(adb, "-d", package)
                if package not in listed:
                    job.log(f"{package} came back on; retrying the disable once", 80)
                    result = adb.shell("pm", "disable-user", "--user", "0", package, timeout=40)
                    time.sleep(10)
                    ok = package in _list(adb, "-d", package)
                    retried.append({"pkg": package, "ok": ok, "detail": (result.output or "").strip()})
                    session.append_log(package, "disable-retry", "Success" if ok else "Failed", (result.output or "").strip())
            elif entry["status"] == "hidden":
                present = package in _list(adb)
                retried.append({"pkg": package, "ok": not present, "detail": "still hidden" if not present else "visible again"})

    session.append_log("adb reboot", "restart", "Success", "Phone booted after restart")
    result = {"booted_at": datetime.now().astimezone().isoformat(timespec="seconds"), "retried": retried}
    session.write_json("restart.json", result)
    job.log("Phone restarted. Unlock it and test the basics.", 90)
    return result


def _pss_for(pss: dict[str, float], package: str) -> float:
    total = 0.0
    for process, value in pss.items():
        if process == package or process.startswith(package + ":"):
            total += value
    return total


def _fmt_int(value) -> str:
    return f"{int(value):,}" if value is not None else "not measured"


def _fmt_mb(value) -> str:
    return human_mb(value) if value is not None else "not measured"


def _fmt_seconds(value) -> str:
    if value is None:
        return "not measured"
    seconds = int(value)
    if seconds >= 3600:
        return f"{seconds // 3600} h {(seconds % 3600) // 60} min"
    return f"{seconds // 60} min {seconds % 60} s"


def _uptime(adb: Adb) -> float | None:
    return parse_uptime(adb.shell("cat", "/proc/uptime", timeout=20).stdout)


def build_report(scan: dict, after: dict, apply_summary: dict | None, session: Session,
                 plan: dict, job: Job) -> dict:
    before_counts = scan.get("counts", {})
    after_counts = after["counts"]
    before_m = scan.get("measurements", {})
    after_m = after["measurements"]

    def change(before, after_value):
        if before is None or after_value is None:
            return None
        return after_value - before

    removed_entries = []
    restricted_entries = []
    disabled_entries = []
    if apply_summary:
        for entry in apply_summary.get("results", []):
            if entry.get("status") == "removed":
                removed_entries.append(entry)
            elif entry.get("status") == "disabled":
                disabled_entries.append(entry)
            elif entry.get("status") == "restricted":
                restricted_entries.append(entry)

    pss_before = before_m.get("meminfo", {}).get("pss_mb", {})
    ram_removed = sum(_pss_for(pss_before, entry["pkg"]) for entry in removed_entries)
    ram_disabled = sum(_pss_for(pss_before, entry["pkg"]) for entry in disabled_entries)
    ram_restricted = sum(_pss_for(pss_before, entry["pkg"]) for entry in restricted_entries)
    ram_freed = ram_removed + ram_disabled

    diskstats = before_m.get("diskstats", {})
    storage_estimated = 0.0
    storage_known = 0
    for entry in removed_entries:
        values = diskstats.get(entry["pkg"])
        if values:
            storage_estimated += values.get("total", 0)
            storage_known += 1

    df_before = before_m.get("df", {})
    df_after = after_m.get("df", {})
    mem_before = before_m.get("meminfo", {})
    mem_after = after_m.get("meminfo", {})

    rows = [
        {"measure": "Apps installed for me", "before": before_counts.get("installed"), "after": after_counts.get("installed"),
         "change": change(before_counts.get("installed"), after_counts.get("installed")), "kind": "int"},
        {"measure": "of which preinstalled (system)", "before": before_counts.get("system"), "after": after_counts.get("system"),
         "change": change(before_counts.get("system"), after_counts.get("system")), "kind": "int"},
        {"measure": "of which downloaded", "before": before_counts.get("downloaded"), "after": after_counts.get("downloaded"),
         "change": change(before_counts.get("downloaded"), after_counts.get("downloaded")), "kind": "int"},
        {"measure": "Disabled apps", "before": before_counts.get("disabled"), "after": after_counts.get("disabled"),
         "change": change(before_counts.get("disabled"), after_counts.get("disabled")), "kind": "int"},
        {"measure": "Storage used on /data", "before": df_before.get("used_mb"), "after": df_after.get("used_mb"),
         "change": change(df_before.get("used_mb"), df_after.get("used_mb")), "kind": "mb"},
        {"measure": "Storage free on /data", "before": df_before.get("free_mb"), "after": df_after.get("free_mb"),
         "change": change(df_before.get("free_mb"), df_after.get("free_mb")), "kind": "mb"},
        {"measure": "RAM used by removed apps (PSS)", "before": round(ram_freed, 1) if pss_before else None, "after": 0,
         "change": -round(ram_freed, 1) if pss_before else None, "kind": "mb"},
        {"measure": "Used RAM (whole phone)", "before": mem_before.get("used_mb"), "after": mem_after.get("used_mb"),
         "change": change(mem_before.get("used_mb"), mem_after.get("used_mb")), "kind": "mb"},
        {"measure": "Free RAM (whole phone)", "before": mem_before.get("free_mb"), "after": mem_after.get("free_mb"),
         "change": change(mem_before.get("free_mb"), mem_after.get("free_mb")), "kind": "mb"},
        {"measure": "Phone on-time when measured", "before": before_m.get("uptime"), "after": after_m.get("uptime"),
         "change": None, "kind": "seconds"},
    ]
    if restricted_entries:
        rows.append({"measure": "RAM used by background-restricted apps (PSS)", "before": round(ram_restricted, 1) if pss_before else None,
                     "after": None, "change": None, "kind": "mb"})

    benchmark_before = session.read_json("benchmark_before.json") or {}
    benchmark_after = session.read_json("benchmark_after.json") or {}
    for package, values in benchmark_before.items():
        if package in benchmark_after:
            rows.append({
                "measure": f"App launch time, {package} (median of 5)",
                "before": values.get("median_s"), "after": benchmark_after[package].get("median_s"),
                "change": round(benchmark_after[package].get("median_s", 0) - values.get("median_s", 0), 3),
                "kind": "seconds_decimal",
            })

    # Verification
    warnings: list[str] = []
    if apply_summary:
        for entry in apply_summary.get("results", []):
            if entry.get("status") == "removed" and entry["pkg"] in after["packages"]:
                warnings.append(f"{entry['pkg']} was reported removed but is still installed.")
            if entry.get("status") == "disabled" and entry["pkg"] not in after["disabled"]:
                warnings.append(f"{entry['pkg']} was disabled but came back on after the restart.")
            if entry.get("status") == "restricted":
                pass
        removed_pkgs = {entry["pkg"] for entry in removed_entries}
        disappeared = set(scan.get("packages", {})) - set(after["packages"])
        unlogged = sorted(disappeared - removed_pkgs)
        if unlogged:
            warnings.append("These packages disappeared without being in the log (possibly removed on the phone): " + ", ".join(unlogged[:10]))
    if not after.get("restarted"):
        warnings.append("The phone was not restarted before this report. Whole-phone RAM and storage comparisons are less meaningful.")

    counts = apply_summary.get("counts", {}) if apply_summary else {}
    notes = [
        "Preinstalled apps live on the read-only system partition. Uninstalling them for user 0 removes their updates, data and cache, so the measured storage freed can be small.",
        "Whole-phone RAM 'before' was measured without a restart and 'after' shortly after one. A freshly restarted phone uses less RAM anyway, so the whole-phone change is not all from debloating.",
        "Disabled apps keep their files and data. Disabling frees RAM, not storage.",
        "If apps were only disabled, storage freed is 0. Used storage can even go up slightly after a restart.",
    ]
    if not pss_before:
        notes.append("Per-process PSS values were not reported by this phone, so RAM freed by removed apps is not measured.")
    if not diskstats:
        notes.append("This phone's diskstats has no per-app sizes, so the storage estimate is not measured.")
    if benchmark_before:
        notes.append("Launch timings are a median of five runs for a sample of apps, not a guarantee for every app.")

    brand = scan.get("device", {}).get("skin_key", "generic")
    manual = []
    for tip in BRAND_TIPS.get(brand, BRAND_TIPS["generic"]):
        manual.append({
            "title": tip[0],
            "path": tip[1],
            "why": tip[2] if len(tip) > 2 else "",
        })
    manual.append({"title": "Lock-screen stories", "path": GLANCE_PATHS.get(brand, GLANCE_PATHS["generic"]),
                   "why": "Use this if the feed is built into the lock screen instead of a removable app."})
    manual.append({"title": "Turn off Developer options", "path": "Settings > Developer options > turn off USB debugging and Developer options",
                   "why": "Banking and UPI apps often refuse to open while Developer options is on."})

    report = {
        "created_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "device": scan.get("device", {}),
        "rows": rows,
        "warnings": warnings,
        "notes": notes,
        "counts": counts,
        "results": apply_summary.get("results", []) if apply_summary else [],
        "failures": apply_summary.get("failures", []) if apply_summary else [],
        "manual": manual,
        "storage_estimated_mb": round(storage_estimated, 1) if storage_known else None,
        "storage_estimated_packages": storage_known,
        "dexopt_before": before_m.get("dexopt", {}),
        "dexopt_after": after_m.get("dexopt", {}),
        "benchmark_before": benchmark_before,
        "benchmark_after": benchmark_after,
        "rollback": {
            "windows": "rollback.bat",
            "linux": "rollback.sh",
            "log": "removal_log.csv",
        },
        "not_restorable": [
            {"pkg": entry.get("package"), "name": entry.get("name"), "note": entry.get("note")}
            for entry in session.undo if not entry.get("restorable", True)
        ],
    }
    session.write_json("report.json", report)
    write_text(session.directory / "report.md", report_markdown(report, rows))
    job.log("Report saved", 98)
    return report


def _display(row) -> tuple[str, str, str]:
    kind = row.get("kind")
    before, after, change = row.get("before"), row.get("after"), row.get("change")
    if kind == "int":
        return _fmt_int(before), _fmt_int(after), ("+" if (change or 0) > 0 else "") + _fmt_int(change)
    if kind == "mb":
        return _fmt_mb(before), _fmt_mb(after), ("+" if (change or 0) > 0 else "") + _fmt_mb(change) if change is not None else "not measured"
    if kind == "seconds":
        return _fmt_seconds(before), _fmt_seconds(after), "—"
    if kind == "seconds_decimal":
        return (f"{before:.3f} s" if before is not None else "not measured",
                f"{after:.3f} s" if after is not None else "not measured",
                f"{change:+.3f} s" if change is not None else "—")
    return str(before), str(after), str(change)


def report_markdown(report: dict, rows: list[dict] | None = None) -> str:
    rows = rows or report["rows"]
    device = report.get("device", {})
    title_name = " ".join(part for part in (device.get("manufacturer"), device.get("model")) if part) or "Android phone"
    lines = [
        "# Debloat report",
        "",
        f"**Phone:** {title_name}  ",
        f"**Android:** {device.get('android', '?')} (SDK {device.get('sdk', '?')})  ",
        f"**Skin:** {device.get('skin') or 'not reported'}  ",
        f"**Created:** {report.get('created_at', '')}",
        "",
        "| Measure | Before | After | Change |",
        "|---|---|---|---|",
    ]
    for row in rows:
        before, after, change = _display(row)
        lines.append(f"| {row['measure']} | {before} | {after} | {change} |")
    lines += ["", "## What was done", ""]
    counts = report.get("counts", {})
    if counts:
        lines.append(
            "Removed: {removed} · Disabled: {disabled} · Muted: {muted} · Background-restricted: {restricted} · "
            "Settings: {setting} · Optimized: {optimized} · Failed: {failed}".format(
                removed=counts.get("removed", 0), disabled=counts.get("disabled", 0),
                muted=counts.get("muted", 0), restricted=counts.get("restricted", 0),
                setting=counts.get("setting", 0), optimized=counts.get("optimized", 0),
                failed=counts.get("failed", 0),
            )
        )
    if report.get("storage_estimated_mb") is not None:
        lines.append(
            f"\nEstimated storage from removed apps' files, data and cache: **{human_mb(report['storage_estimated_mb'])}** "
            f"({report['storage_estimated_packages']} apps had per-app sizes)."
        )
    else:
        lines.append("\nEstimated storage: not measured (this phone has no per-app sizes in diskstats).")
    if report.get("dexopt_before"):
        lines.append(f"Dexopt status before: {report['dexopt_before']}")
        lines.append(f"Dexopt status after: {report.get('dexopt_after')}")

    if report.get("results"):
        lines += ["", "## Results", "", "| App | Action | Result | Detail |", "|---|---|---|---|"]
        for entry in report["results"]:
            detail = str(entry.get("detail") or "").replace("|", "/")[:180]
            lines.append(f"| {entry.get('name') or entry.get('pkg')} | {entry.get('action')} | {entry.get('status')} | {detail} |")
    if report.get("failures"):
        lines += ["", "## Failed or refused", ""]
        for entry in report["failures"]:
            lines.append(f"- **{entry.get('name') or entry.get('pkg')}**: {entry.get('detail')}")
    if report.get("warnings"):
        lines += ["", "## Warnings", ""]
        lines += [f"- {warning}" for warning in report["warnings"]]
    if report.get("notes"):
        lines += ["", "## Notes", ""]
        lines += [f"- {note}" for note in report["notes"]]
    if report.get("manual"):
        lines += ["", "## Do these on the phone", ""]
        for tip in report["manual"]:
            lines.append(f"- **{tip['title']}**: {tip['path']}. {tip.get('why', '')}")
    if report.get("not_restorable"):
        lines += ["", "## Cannot be restored by the undo file", ""]
        for entry in report["not_restorable"]:
            lines.append(f"- {entry.get('name') or entry.get('pkg')}: {entry.get('note', '')}")
    lines += [
        "", "## How to undo", "",
        "Turn on USB debugging, then run `rollback.bat` (Windows) or `sh rollback.sh` (Linux/macOS) from this session folder.",
        "Preinstalled apps can also be restored by a factory reset. Downloaded-type apps must be reinstalled from the Play Store.",
        "", "Major system updates can bring some apps back. Run the tool again afterwards.", "",
    ]
    return "\n".join(lines)


def collect_after(adb: Adb, session: Session, scan: dict, plan: dict,
                  apply_summary: dict | None, job: Job, *, min_uptime: int = 180,
                  restarted: bool = False) -> dict:
    job.log("Measuring the phone after the changes", 20)
    uptime = _uptime(adb) or 0
    wait = max(0, min_uptime - int(uptime))
    if wait:
        job.log(f"Waiting {wait} s so the phone has been on for at least {min_uptime // 60} minutes", 25)
        while wait > 0:
            time.sleep(min(30, wait))
            wait -= 30
            uptime = _uptime(adb) or uptime
            job.log(f"Still waiting ({max(0, min_uptime - int(uptime))} s)", 30)

    plain = _list(adb)
    system = _list(adb, "-s")
    downloaded = _list(adb, "-3")
    disabled = _list(adb, "-d")
    all_pkgs = _list(adb, "-f", "-u")
    session.save_raw("packages_after.txt", "\n".join(f"package:{pkg}" for pkg in plain))
    session.save_raw("packages_after_system.txt", "\n".join(f"package:{pkg}" for pkg in system))
    session.save_raw("packages_after_downloaded.txt", "\n".join(f"package:{pkg}" for pkg in downloaded))
    session.save_raw("packages_after_disabled.txt", "\n".join(f"package:{pkg}" for pkg in disabled))
    session.save_raw("packages_after_all.txt", "\n".join(f"package:{path}={pkg}" if path else f"package:{pkg}" for pkg, path in all_pkgs.items()))

    df_raw = adb.shell("df", "/data", timeout=30).stdout
    meminfo_raw = adb.shell("dumpsys", "meminfo", timeout=90).stdout
    uptime_raw = adb.shell("uptime", timeout=20).stdout
    proc_uptime = adb.shell("cat", "/proc/uptime", timeout=20).stdout
    diskstats_raw = adb.shell("dumpsys", "diskstats", timeout=45).stdout
    battery_raw = adb.shell("dumpsys", "battery", timeout=20).stdout
    dexopt_raw = adb.shell("dumpsys", "package", "dexopt", timeout=90).stdout
    session.save_raw("df_after.txt", df_raw)
    session.save_raw("meminfo_after.txt", meminfo_raw)
    session.save_raw("uptime_after.txt", uptime_raw + ("" if uptime_raw.endswith("\n") else "\n") + proc_uptime)
    session.save_raw("diskstats_after.txt", diskstats_raw)
    session.save_raw("battery_after.txt", battery_raw)
    session.save_raw("dexopt_after.txt", dexopt_raw)

    packages = {
        package: {"path": all_pkgs.get(package, ""), "system": package in system,
                  "downloaded": package in downloaded, "disabled": package in disabled}
        for package in plain
    }
    after = {
        "counts": {"installed": len(plain), "system": len(system), "downloaded": len(downloaded), "disabled": len(disabled)},
        "packages": packages,
        "disabled": set(disabled),
        "measurements": {
            "df": parse_df(df_raw),
            "meminfo": parse_meminfo(meminfo_raw),
            "diskstats": parse_diskstats(diskstats_raw),
            "uptime": parse_uptime(proc_uptime),
            "uptime_text": uptime_raw.strip(),
            "battery": parse_battery(battery_raw),
            "dexopt": parse_dexopt_status(dexopt_raw),
        },
        "restarted": restarted,
    }
    session.write_json("after.json", {**after, "disabled": sorted(after["disabled"]), "packages": packages})
    report = build_report(scan, after, apply_summary, session, plan, job)
    return report
