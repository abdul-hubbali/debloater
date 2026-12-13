"""Apply approved changes with undo lines written first and read-back checks."""

from __future__ import annotations

import statistics
import time
from datetime import datetime

from .adb import Adb
from .catalog import items_by_id
from .parsers import parse_appops_mode
from .work import Job, Session

RESTRICT_OPS = ("RUN_ANY_IN_BACKGROUND", "RUN_IN_BACKGROUND")
BENCHMARK_PREFERENCE = [
    "com.android.chrome", "com.google.android.youtube", "com.google.android.apps.maps",
    "com.google.android.apps.photos", "com.google.android.gm", "com.google.android.dialer",
    "com.android.settings", "com.google.android.deskclock",
]
EXEMPT_BUCKETS = {"5", "50", "exempted", "never"}


class ApplyError(RuntimeError):
    pass


def _out(result) -> str:
    return (result.output or "").strip()


def _disconnected(text: str) -> bool:
    lowered = text.lower()
    return any(marker in lowered for marker in (
        "device offline", "no devices/emulators found", "device not found",
        "error: closed", "connection reset", "adb: device",
    ))


def _appops(adb: Adb, sdk: int, *args: str):
    if sdk >= 24:
        return adb.shell("cmd", "appops", *args, timeout=30)
    return adb.shell("appops", *args, timeout=30)


def _package_present(adb: Adb, package: str) -> bool:
    result = adb.shell("pm", "list", "packages", "--user", "0", package, timeout=20)
    return f"package:{package}" in result.stdout


def _package_disabled(adb: Adb, package: str) -> bool:
    result = adb.shell("pm", "list", "packages", "--user", "0", "-d", package, timeout=20)
    return f"package:{package}" in result.stdout


def _standby(adb: Adb, package: str) -> str:
    result = adb.shell("am", "get-standby-bucket", package, timeout=20)
    return result.stdout.strip().splitlines()[-1].strip() if result.stdout.strip() else ""


def _appops_mode(adb: Adb, sdk: int, package: str, operation: str) -> str | None:
    result = _appops(adb, sdk, "get", package, operation)
    return parse_appops_mode(result.stdout + "\n" + result.stderr, operation)


def _add_undo(session: Session, package: str, name: str, action: str,
              undo_shell: list[str], *, restorable: bool = True, note: str = "") -> None:
    session.append_undo({
        "time": datetime.now().astimezone().isoformat(timespec="seconds"),
        "package": package,
        "name": name,
        "action": action,
        "restorable": restorable,
        "undo_shell": undo_shell,
        "note": note,
    })


def _record(session: Session, package: str, action: str, result: str, detail: str = "") -> None:
    session.append_log(package, action, result, detail)


def _apply_restrict(adb: Adb, session: Session, item: dict, sdk: int, job: Job) -> tuple[str, str]:
    package = item["pkg"]
    undo: list[str] = []
    planned: list[tuple[str, str, str]] = []  # (operation, old_mode, new_mode)
    changed = 0
    details: list[str] = []
    for operation in RESTRICT_OPS:
        if operation == "RUN_ANY_IN_BACKGROUND" and sdk < 28:
            continue
        if operation == "RUN_IN_BACKGROUND" and sdk < 24:
            continue
        old = _appops_mode(adb, sdk, package, operation)
        if old is None:
            continue
        if old == "ignore":
            details.append(f"{operation} already ignored")
            continue
        prefix = "cmd appops" if sdk >= 24 else "appops"
        undo.append(f"{prefix} set {package} {operation} {old}")
        planned.append((operation, old, "ignore"))
    if sdk >= 30:
        old_bucket = _standby(adb, package)
        if old_bucket and old_bucket not in EXEMPT_BUCKETS and old_bucket != "restricted":
            undo.append(f"am set-standby-bucket {package} {old_bucket}")
            planned.append(("standby", old_bucket, "restricted"))

    # The undo commands must be on disk before the first change is made.
    if undo:
        _add_undo(session, package, item.get("name", package), "restrict", undo)

    for operation, old, new in planned:
        if operation == "standby":
            result = adb.shell("am", "set-standby-bucket", package, new, timeout=20)
            if _standby(adb, package) == "restricted":
                changed += 1
                details.append("standby bucket restricted")
            else:
                details.append(f"standby bucket failed: {_out(result)[:100]}")
            continue
        result = _appops(adb, sdk, "set", package, operation, new)
        after = _appops_mode(adb, sdk, package, operation)
        if after == "ignore":
            changed += 1
            details.append(f"{operation} ignored")
        else:
            details.append(f"{operation} failed: {_out(result)[:120]}")
    if not changed:
        return "failed", "; ".join(details) or "No background restriction could be applied"
    _record(session, package, "restrict", "Success", "; ".join(details))
    return "restricted", "; ".join(details)


def _apply_mute(adb: Adb, session: Session, item: dict, sdk: int, job: Job) -> tuple[str, str]:
    package = item["pkg"]
    undo: list[str] = []
    planned_ops: list[tuple[str, str]] = []
    details: list[str] = []
    changed = 0

    for operation in ("POST_NOTIFICATION",):
        if sdk < 33:
            continue
        old = _appops_mode(adb, sdk, package, operation)
        if old is None or old == "ignore":
            continue
        undo.append(f"cmd appops set {package} {operation} {old}")
        planned_ops.append((operation, "ignore"))

    for operation in RESTRICT_OPS:
        if operation == "RUN_ANY_IN_BACKGROUND" and sdk < 28:
            continue
        if operation == "RUN_IN_BACKGROUND" and sdk < 24:
            continue
        old = _appops_mode(adb, sdk, package, operation)
        if old is None or old == "ignore":
            continue
        prefix = "cmd appops" if sdk >= 24 else "appops"
        undo.append(f"{prefix} set {package} {operation} {old}")
        planned_ops.append((operation, "ignore"))

    old_bucket = ""
    if sdk >= 30:
        old_bucket = _standby(adb, package)
        if old_bucket and old_bucket not in EXEMPT_BUCKETS and old_bucket != "restricted":
            undo.append(f"am set-standby-bucket {package} {old_bucket}")

    granted = False
    if sdk >= 33:
        package_dump = adb.shell("dumpsys", "package", package, timeout=45).stdout
        granted = "POST_NOTIFICATIONS: granted=true" in package_dump or "android.permission.POST_NOTIFICATIONS: granted=true" in package_dump
        if granted:
            undo.append(f"pm grant {package} android.permission.POST_NOTIFICATIONS")
        undo.append(f"pm clear-permission-flags {package} android.permission.POST_NOTIFICATIONS user-set user-fixed")

    if undo:
        _add_undo(session, package, item.get("name", package), "mute", undo)

    for operation, new in planned_ops:
        result = _appops(adb, sdk, "set", package, operation, new)
        if _appops_mode(adb, sdk, package, operation) == "ignore":
            changed += 1
            details.append(f"{operation} ignored")
        else:
            details.append(f"{operation} failed: {_out(result)[:100]}")

    if old_bucket and old_bucket not in EXEMPT_BUCKETS and old_bucket != "restricted":
        adb.shell("am", "set-standby-bucket", package, "restricted", timeout=20)
        if _standby(adb, package) == "restricted":
            changed += 1
            details.append("standby bucket restricted")

    if sdk >= 33:
        if granted:
            adb.shell("pm", "revoke", package, "android.permission.POST_NOTIFICATIONS", timeout=25)
            details.append("notification permission revoked")
        adb.shell("pm", "set-permission-flags", package, "android.permission.POST_NOTIFICATIONS", "user-set", "user-fixed", timeout=25)
        changed += 1

    if not changed:
        manual = "Android 12 or older: turn this store's notifications off in Settings > Apps > [store] > Notifications."
        _record(session, package, "mute", "Failed", "; ".join(details) or manual)
        return "failed", manual
    if undo:
        _record(session, package, "mute", "Success", "; ".join(details))
    return "muted", "; ".join(details)


def _apply_remove(adb: Adb, session: Session, item: dict, sdk: int, policy: str,
                  job: Job) -> tuple[str, str]:
    package = item["pkg"]
    action = item.get("action", "uninstall")
    if action == "mute":
        return _apply_mute(adb, session, item, sdk, job)

    downloaded = bool(item.get("downloaded"))
    if action in {"uninstall", "disable", "hide"}:
        # Android 8 and older cannot restore a system app after uninstalling it.
        if sdk < 26 and not downloaded:
            action = "hide" if sdk <= 22 else "disable"
        if item.get("action") == "disable":
            action = "disable"

    if action == "disable":
        undo = [f"pm enable --user 0 {package}"]
        _add_undo(session, package, item.get("name", package), "disable", undo)
        result = adb.shell("pm", "disable-user", "--user", "0", package, timeout=40)
        text = _out(result)
        if "disabled" in text.lower() and _package_disabled(adb, package):
            _record(session, package, "disable", "Success", text)
            return "disabled", text or "Disabled"
        if sdk <= 22:
            return _apply_hide(adb, session, item, job, prefix="Disable failed; ")
        detail = text or "pm disable-user did not report success"
        # A store ColorOS will not let us disable is muted instead (still quiet, still reversible).
        if item.get("group") == "App stores":
            status, extra = _apply_mute(adb, session, item, sdk, job)
            if status == "muted":
                _record(session, package, "disable", "Muted instead", detail)
                return "muted", f"Disable refused ({detail}). {extra}"
        if policy == "restrict":
            status, extra = _apply_restrict(adb, session, item, sdk, job)
            if status == "restricted":
                _record(session, package, "disable", "Restricted instead", detail)
                return "restricted", f"Disable failed ({detail}). {extra}"
        _record(session, package, "disable", "Failed", detail)
        return "failed", detail

    if action == "hide":
        return _apply_hide(adb, session, item, job)

    # Uninstall
    undo = [f"cmd package install-existing --user 0 {package}"]
    restorable = True
    note = ""
    if downloaded:
        restorable = False
        note = "Downloaded-type app: the system has no copy, so rollback cannot restore it. Reinstall from the Play Store if needed."
        undo = []
    _add_undo(session, package, item.get("name", package), "uninstall", undo,
              restorable=restorable, note=note)
    result = adb.shell("pm", "uninstall", "--user", "0", package, timeout=60)
    text = _out(result)
    if _disconnected(text):
        raise ApplyError(f"The phone disconnected while removing {package}. Reconnect it before continuing.")
    if text.lower().startswith("success") or "success" == text.strip().lower():
        try:
            time.sleep(0.2)
        except Exception:
            pass
        if not _package_present(adb, package):
            _record(session, package, "uninstall", "Success", text)
            return "removed", note or text
        detail = "The command reported Success but the package is still listed"
    else:
        detail = text or "pm uninstall did not report Success"

    # Refusal ladder: mute a store, then disable, then restrict/leave.
    if item.get("uad_list") in {"Oem", "Misc"} and item.get("group") == "App stores":
        status, extra = _apply_mute(adb, session, item, sdk, job)
        if status == "muted":
            _record(session, package, "uninstall", "Muted instead", detail)
            return "muted", f"Removal refused ({detail}). {extra}"
    if sdk >= 23:
        undo_disable = [f"pm enable --user 0 {package}"]
        _add_undo(session, package, item.get("name", package), "disable", undo_disable)
        disabled = adb.shell("pm", "disable-user", "--user", "0", package, timeout=40)
        disabled_text = _out(disabled)
        if "disabled" in disabled_text.lower() and _package_disabled(adb, package):
            _record(session, package, "uninstall", "Disabled instead", detail)
            return "disabled", f"Removal refused ({detail}). Disabled instead."
    if policy == "restrict":
        status, extra = _apply_restrict(adb, session, item, sdk, job)
        if status == "restricted":
            _record(session, package, "uninstall", "Restricted instead", detail)
            return "restricted", f"Removal refused ({detail}). Background activity restricted."
    _record(session, package, "uninstall", "Failed", detail)
    return "failed", detail


def _apply_hide(adb: Adb, session: Session, item: dict, job: Job, prefix: str = "") -> tuple[str, str]:
    package = item["pkg"]
    undo = [f"pm unhide --user 0 {package}"]
    _add_undo(session, package, item.get("name", package), "hide", undo)
    result = adb.shell("pm", "hide", "--user", "0", package, timeout=40)
    text = _out(result)
    if "new hidden state: true" in text.lower() or "hidden" in text.lower():
        _record(session, package, "hide", "Success", text)
        return "hidden", prefix + (text or "Hidden")
    _record(session, package, "hide", "Failed", text)
    return "failed", prefix + (text or "pm hide failed")


def _apply_setting(adb: Adb, session: Session, item: dict, job: Job) -> tuple[str, str]:
    key = item["pkg"]
    old = adb.shell("settings", "get", "global", key, timeout=20).stdout.strip()
    if not old or old == "null":
        old = str(item.get("old") or "")
    if old and old != "null":
        _add_undo(session, key, item.get("name", key), "setting", [f"settings put global {key} {old}"])
    else:
        _add_undo(session, key, item.get("name", key), "setting", [], restorable=False,
                  note="The previous value was not reported, so this setting cannot be restored automatically.")
    result = adb.shell("settings", "put", "global", key, str(item.get("new", "0")), timeout=20)
    after = adb.shell("settings", "get", "global", key, timeout=20).stdout.strip()
    if after == str(item.get("new", "0")):
        _record(session, key, "setting", "Success", f"{old} -> {after}")
        return "setting", f"{key}: {old} -> {after}"
    detail = _out(result) or f"Read back '{after}'"
    _record(session, key, "setting", "Failed", detail)
    return "failed", detail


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


def _apply_optimize(adb: Adb, session: Session, item: dict, scan: dict, selected: list[dict], job: Job) -> tuple[str, str]:
    excluded = {entry["pkg"] for entry in selected if entry.get("kind") == "remove"}
    job.log("Measuring app launch times before optimization", 82)
    before = _benchmark(adb, scan, excluded, job)
    session.write_json("benchmark_before.json", before)
    job.log("Running Android's bg-dexopt-job (this can take 5–20 minutes)", 84)
    result = adb.shell("cmd", "package", "bg-dexopt-job", timeout=1800)
    text = _out(result)
    if _disconnected(text):
        raise ApplyError("The phone disconnected while optimizing apps.")
    job.log("Measuring app launch times after optimization", 92)
    after = _benchmark(adb, scan, excluded, job)
    session.write_json("benchmark_after.json", after)
    _add_undo(session, "cmd package bg-dexopt-job", item.get("name", "Optimize"), "optimize", [],
              restorable=False, note="Optimization is a maintenance job; it does not need to be undone.")
    _record(session, "cmd package bg-dexopt-job", "optimize", "Success" if result.ok else "Failed", text[:300])
    comparison = []
    for package, values in before.items():
        if package in after:
            comparison.append({
                "package": package,
                "before_s": values["median_s"],
                "after_s": after[package]["median_s"],
            })
    if not result.ok and "unknown" in text.lower():
        return "failed", text or "bg-dexopt-job is not available on this phone"
    return "optimized", f"{text or 'Completed'}" + (f" ({len(comparison)} apps benchmarked)" if comparison else " (no launch benchmark was possible)")


def apply_selection(adb: Adb, session: Session, plan: dict, scan: dict,
                    selected_ids: list[str], policy: str, job: Job) -> dict:
    if scan.get("blocked"):
        raise ApplyError(scan["blocked"])
    items = items_by_id(plan)
    selected = [items[item_id] for item_id in selected_ids if item_id in items and items[item_id].get("kind") != "manual"]
    if not selected:
        raise ApplyError("Nothing was selected.")
    sdk = int(scan.get("device", {}).get("sdk") or 0)
    started = datetime.now().astimezone().isoformat(timespec="seconds")
    results: list[dict] = []
    counts = {"removed": 0, "disabled": 0, "hidden": 0, "muted": 0, "restricted": 0,
              "setting": 0, "optimized": 0, "failed": 0, "skipped": 0}

    total = max(1, len(selected))
    for index, item in enumerate(selected):
        progress = 8 + int(70 * index / total)
        job.log(f"{item.get('action', 'change').title()}: {item.get('name', item['pkg'])}", progress)
        kind = item.get("kind")
        try:
            if kind == "remove":
                status, detail = _apply_remove(adb, session, item, sdk, policy, job)
            elif kind == "restrict":
                status, detail = _apply_restrict(adb, session, item, sdk, job)
            elif kind == "setting":
                status, detail = _apply_setting(adb, session, item, job)
            elif kind == "optimize":
                status, detail = _apply_optimize(adb, session, item, scan, selected, job)
            else:
                status, detail = "skipped", "Unsupported item"
        except ApplyError:
            raise
        except Exception as exc:
            status, detail = "failed", str(exc)
            _record(session, item.get("pkg", "?"), item.get("action", "?"), "Failed", detail)
        mapped = {
            "removed": "removed", "disabled": "disabled", "hidden": "hidden",
            "muted": "muted", "restricted": "restricted", "setting": "setting",
            "optimized": "optimized", "failed": "failed", "skipped": "skipped",
        }.get(status, "failed")
        counts[mapped] = counts.get(mapped, 0) + 1
        results.append({
            "id": item.get("id"),
            "pkg": item.get("pkg"),
            "name": item.get("name"),
            "action": item.get("action"),
            "status": status,
            "detail": detail,
        })

    finished = datetime.now().astimezone().isoformat(timespec="seconds")
    failures = [entry for entry in results if entry["status"] == "failed"]
    summary = {
        "started_at": started,
        "finished_at": finished,
        "policy": policy,
        "counts": counts,
        "results": results,
        "failures": failures,
        "undo_file": str(session.directory / "rollback.bat"),
        "undo_script": str(session.directory / "rollback.sh"),
        "log_file": str(session.directory / "removal_log.csv"),
        "manual": [
            "Test calls, SMS, mobile data, Wi-Fi, Bluetooth, camera, notifications, alarms, Play Store and banking apps.",
            "Turn on USB debugging and run rollback.bat or rollback.sh to undo everything that can be undone.",
        ],
    }
    session.write_json("apply_summary.json", summary)
    job.log("Changes finished", 80)
    return summary
