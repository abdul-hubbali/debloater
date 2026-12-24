"""Read-only phone scan: identity, inventory, protected roles and measurements."""

from __future__ import annotations

import json
import re
from pathlib import Path

from .adb import Adb, AdbError
from .catalog import detect_brand
from .parsers import (
    parse_battery,
    parse_component_package,
    parse_device_policy,
    parse_dexopt_status,
    parse_df,
    parse_diskstats,
    parse_input_method,
    parse_meminfo,
    parse_package_list,
    parse_role_holders,
    parse_uptime,
    parse_webview,
)
from .utils import write_text


class ScanError(RuntimeError):
    pass


def _save(session: Path, name: str, text: str) -> Path:
    path = session / name
    write_text(path, text + ("\n" if text and not text.endswith("\n") else ""))
    return path


def _package_list(adb: Adb, *flags: str, timeout: float = 60) -> tuple[dict[str, str], str]:
    """Run pm list packages with --user 0, falling back on very old phones."""
    result = adb.shell("pm", "list", "packages", "--user", "0", *flags, timeout=timeout)
    output = result.stdout.strip()
    combined = result.output.lower()
    if not result.ok or "unknown option" in combined or "error:" in combined or "exception" in combined:
        fallback = adb.shell("pm", "list", "packages", *flags, timeout=timeout)
        if fallback.stdout.strip():
            return parse_package_list(fallback.stdout), fallback.output
        raise ScanError(result.output or fallback.output or "pm list packages failed")
    return parse_package_list(output), result.output


def _shell_text(adb: Adb, *args: str, timeout: float = 60) -> str:
    result = adb.shell(*args, timeout=timeout)
    return result.stdout


def scan_phone(adb: Adb, session: Path, job) -> dict:
    """Scan the connected phone and write the before-state files.

    Read-only: no command in this function changes the phone.
    """
    session.mkdir(parents=True, exist_ok=True)
    job.log("Checking the connection", 5)
    devices = adb.devices()
    selected = next((d for d in devices if d["serial"] == adb.serial), None)
    if selected is None:
        raise ScanError("The selected phone is no longer connected. Reconnect it and scan again.")
    if selected["state"] != "device":
        raise ScanError(f"Phone state is '{selected['state']}'. Unlock it and tap Allow on the USB debugging prompt.")
    adb.version()

    job.log("Reading phone identity", 12)
    props = adb.getprop_all()
    if not props:
        raise ScanError("The phone did not return its properties. Unlock it, check USB debugging and try again.")
    device = detect_brand(props)
    if not device["sdk"]:
        raise ScanError("Could not determine the Android SDK version. This phone is not supported.")
    if device["sdk"] < 21:
        raise ScanError("Android 4.4 or older is not supported: without root, ADB cannot remove an app for one user.")
    _save(session, "getprop.txt", "\n".join(f"[{k}]: [{v}]" for k, v in sorted(props.items())))

    job.log("Checking users and device management", 20)
    users_raw = _shell_text(adb, "pm", "list", "users")
    _save(session, "users.txt", users_raw)
    user_ids = [int(value) for value in re.findall(r"UserInfo\{(\d+):", users_raw)]
    other_users = sorted(uid for uid in user_ids if uid != 0)
    policy_raw = _shell_text(adb, "dumpsys", "device_policy")
    _save(session, "device_policy.txt", policy_raw)
    management = parse_device_policy(policy_raw)

    job.log("Listing installed apps", 30)
    all_pkgs, all_raw = _package_list(adb, "-f", "-u")
    plain_pkgs, plain_raw = _package_list(adb)
    system_pkgs, system_raw = _package_list(adb, "-s")
    downloaded_pkgs, downloaded_raw = _package_list(adb, "-3")
    disabled_pkgs, disabled_raw = _package_list(adb, "-d")
    _save(session, "packages_before_all.txt", "\n".join(f"package:{path}={pkg}" if path else f"package:{pkg}" for pkg, path in all_pkgs.items()))
    _save(session, "packages_before.txt", "\n".join(f"package:{pkg}" for pkg in plain_pkgs))
    _save(session, "packages_before_system.txt", "\n".join(f"package:{pkg}" for pkg in system_pkgs))
    _save(session, "packages_before_downloaded.txt", "\n".join(f"package:{pkg}" for pkg in downloaded_pkgs))
    _save(session, "packages_before_disabled.txt", "\n".join(f"package:{pkg}" for pkg in disabled_pkgs))

    packages: dict[str, dict] = {}
    for package in plain_pkgs:
        packages[package] = {
            "path": all_pkgs.get(package, ""),
            "system": package in system_pkgs,
            "downloaded": package in downloaded_pkgs,
            "disabled": package in disabled_pkgs,
        }

    job.log("Finding protected apps and roles", 45)
    protected: dict[str, str] = {}

    def protect(package: str | None, reason: str) -> None:
        if not package:
            return
        package = package.strip()
        if re.match(r"^[A-Za-z][A-Za-z0-9_]*(?:\.[A-Za-z0-9_]+)+$", package):
            protected.setdefault(package, reason)

    home_raw = _shell_text(
        adb, "cmd", "package", "resolve-activity", "--brief",
        "-a", "android.intent.action.MAIN", "-c", "android.intent.category.HOME",
    )
    _save(session, "home_activity.txt", home_raw)
    home_candidates = parse_component_package(home_raw)
    if not home_candidates and "unknown command" in home_raw.lower():
        activities = _shell_text(adb, "dumpsys", "activity", "activities")
        _save(session, "dumpsys_activities.txt", activities)
        home_candidates = parse_component_package(activities)
    for package in home_candidates:
        if package not in {"android", "com.android.internal"}:
            protect(package, "the home screen")
            break

    ime_raw = _shell_text(adb, "settings", "get", "secure", "default_input_method")
    _save(session, "default_input_method.txt", ime_raw)
    for package in parse_input_method(ime_raw):
        protect(package, "the keyboard")

    def role(role_name: str, *fallbacks: tuple[str, ...]) -> list[str]:
        found: list[str] = []
        if device["sdk"] >= 29:
            raw = _shell_text(adb, "cmd", "role", "get-role-holders", role_name)
            _save(session, f"role_{role_name.rsplit('.', 1)[-1].lower()}.txt", raw)
            if "error" not in raw.lower() and "unknown" not in raw.lower():
                found = parse_role_holders(raw)
        for fallback in fallbacks:
            if found:
                break
            raw = _shell_text(adb, *fallback)
            found = parse_role_holders(raw)
            if found:
                _save(session, f"role_{role_name.rsplit('.', 1)[-1].lower()}_fallback.txt", raw)
        return found

    for package in role("android.app.role.DIALER", ("settings", "get", "secure", "dialer_default_application")):
        protect(package, "the dialer")
    for package in role("android.app.role.SMS", ("settings", "get", "secure", "sms_default_application")):
        protect(package, "the SMS app")
    for package in role("android.app.role.BROWSER"):
        protect(package, "the default browser")
    for package in role("android.app.role.ASSISTANT", ("settings", "get", "secure", "assistant"), ("settings", "get", "secure", "voice_interaction_service")):
        protect(package, "the assistant")

    accessibility_raw = _shell_text(adb, "settings", "get", "secure", "enabled_accessibility_services")
    _save(session, "accessibility_services.txt", accessibility_raw)
    for package in parse_role_holders(accessibility_raw.replace(":", " ")):
        protect(package, "an accessibility service")

    webview_raw = _shell_text(adb, "dumpsys", "webviewupdate")
    _save(session, "webviewupdate.txt", webview_raw)
    for package in parse_webview(webview_raw):
        protect(package, "the WebView")
    if device["sdk"] <= 28 and "com.android.chrome" in webview_raw:
        protect("com.android.chrome", "the WebView on this Android version")

    preferred_raw = _shell_text(adb, "dumpsys", "package", "preferred-activities")
    _save(session, "preferred_activities.txt", preferred_raw)
    if device["sdk"] < 29:
        for package in parse_component_package(preferred_raw):
            protect(package, "a default app")

    for package in management.get("owners", []):
        protect(package, "a device/profile owner")
    for package in management.get("admins", []):
        protect(package, "a device admin")

    job.log("Reading storage and memory", 60)
    settings_before: dict[str, str] = {}
    for key in ("wifi_scan_always_enabled", "ble_scan_always_enabled",
                "window_animation_scale", "transition_animation_scale", "animator_duration_scale"):
        value = _shell_text(adb, "settings", "get", "global", key).strip()
        settings_before[key] = value
    _save(session, "settings_before.txt", json.dumps(settings_before, indent=2))

    df_raw = _shell_text(adb, "df", "/data")
    _save(session, "df_before.txt", df_raw)
    meminfo_raw = _shell_text(adb, "dumpsys", "meminfo", timeout=90)
    _save(session, "meminfo_before.txt", meminfo_raw)
    diskstats_raw = _shell_text(adb, "dumpsys", "diskstats")
    _save(session, "diskstats_before.txt", diskstats_raw)
    uptime_raw = _shell_text(adb, "uptime")
    _save(session, "uptime_before.txt", uptime_raw)
    proc_uptime_raw = _shell_text(adb, "cat", "/proc/uptime")
    _save(session, "proc_uptime_before.txt", proc_uptime_raw)
    battery_raw = _shell_text(adb, "dumpsys", "battery")
    _save(session, "battery_before.txt", battery_raw)
    dexopt_raw = _shell_text(adb, "dumpsys", "package", "dexopt", timeout=90)
    _save(session, "dexopt_before.txt", dexopt_raw)

    job.log("Loading the UAD-ng catalog", 72)
    measurements = {
        "df": parse_df(df_raw),
        "meminfo": parse_meminfo(meminfo_raw),
        "diskstats": parse_diskstats(diskstats_raw),
        "uptime": parse_uptime(proc_uptime_raw),
        "uptime_text": uptime_raw.strip(),
        "battery": parse_battery(battery_raw),
        "dexopt": parse_dexopt_status(dexopt_raw),
    }
    scan = {
        "device": device,
        "management": management,
        "other_users": other_users,
        "counts": {
            "installed": len(plain_pkgs),
            "system": len(system_pkgs),
            "downloaded": len(downloaded_pkgs),
            "disabled": len(disabled_pkgs),
        },
        "packages": packages,
        "protected": protected,
        "settings": settings_before,
        "measurements": measurements,
        "blocked": None,
        "raw_files": sorted(path.name for path in session.glob("*.txt")),
    }
    if management.get("managed"):
        scan["blocked"] = (
            "This phone appears to be managed by a work or school organisation "
            "(a device or profile owner is active). Debloating is blocked. "
            "Ask your IT department instead."
        )
    write_text(session / "scan.json", json.dumps(scan, indent=2))
    job.log("Scan complete", 78)
    return scan
