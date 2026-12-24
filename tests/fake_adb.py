#!/usr/bin/env python3
"""A tiny stateful fake adb used by the test suite.

It understands only the commands Debloater sends. The state file path is
passed through the FAKE_ADB_STATE environment variable.
"""

from __future__ import annotations

import json
import os
import shlex
import sys
from pathlib import Path

STATE_PATH = Path(os.environ.get("FAKE_ADB_STATE", ""))
STATE = json.loads(STATE_PATH.read_text(encoding="utf-8"))


def save() -> None:
    STATE_PATH.write_text(json.dumps(STATE, indent=2), encoding="utf-8")


def prop(name: str) -> str:
    props = {
        "ro.product.manufacturer": STATE.get("manufacturer", "Google"),
        "ro.product.brand": STATE.get("brand", "google"),
        "ro.product.model": STATE.get("model", "Pixel 7"),
        "ro.product.marketname": STATE.get("market_name", "Pixel 7"),
        "ro.build.version.release": STATE.get("release", "13"),
        "ro.build.version.sdk": str(STATE.get("sdk", 33)),
        "ro.build.display.id": STATE.get("build", "TQ3A.230805.001"),
        "ro.config.low_ram": STATE.get("low_ram", "false"),
        "sys.boot_completed": "1",
    }
    props.update(STATE.get("props", {}))
    return props.get(name, "")


def package_names(flags: set[str], filtered: str | None) -> list[str]:
    installed = list(STATE.get("installed", []))
    disabled = set(STATE.get("disabled", []))
    hidden = set(STATE.get("hidden", []))
    system = set(STATE.get("system", []))
    downloaded = set(STATE.get("downloaded", []))
    if "-d" in flags:
        names = [name for name in installed if name in disabled]
    elif "-u" not in flags:
        names = [name for name in installed if name not in disabled and name not in hidden]
    else:
        names = installed
    if "-s" in flags:
        names = [name for name in names if name in system]
    if "-3" in flags:
        names = [name for name in names if name in downloaded]
    if filtered:
        names = [name for name in names if name == filtered]
    return names


def pm_list(rest: list[str]) -> None:
    flags: set[str] = set()
    filtered = None
    index = 0
    while index < len(rest):
        token = rest[index]
        if token == "--user":
            index += 2
            continue
        if token.startswith("-"):
            flags.add(token)
        elif token != "0":
            filtered = token
        index += 1
    names = package_names(flags, filtered)
    for name in names:
        if "-f" in flags:
            if name in set(STATE.get("downloaded", [])):
                path = f"/data/app/{name}/base.apk"
            else:
                path = f"/system/app/{name.rsplit('.', 1)[-1]}/{name}.apk"
            print(f"package:{path}={name}")
        else:
            print(f"package:{name}")


def settings_get(namespace: str, key: str) -> None:
    secure = {
        "default_input_method": STATE.get("input_method", "com.google.android.inputmethod.latin/com.android.inputmethod.latin.LatinIME"),
        "enabled_accessibility_services": "",
        "dialer_default_application": STATE.get("dialer", "com.google.android.dialer"),
        "sms_default_application": STATE.get("sms", "com.google.android.apps.messaging"),
        "assistant": "",
        "voice_interaction_service": "",
    }
    if namespace == "secure":
        print(secure.get(key, ""))
    else:
        print(STATE.get("settings", {}).get(key, ""))


def appops_value(package: str, operation: str) -> str:
    return STATE.setdefault("appops", {}).get(f"{package}|{operation}", "allow")


def handle_su(command: str) -> None:
    """Model `su -c '<cmd>'` / `su 0 <cmd>`. State keys: root (bool), su_style ('dash_c' or 'uid')."""
    STATE.setdefault("su_calls", []).append(command)
    save()
    if not STATE.get("root"):
        print("/system/bin/sh: su: inaccessible or not found")
        raise SystemExit(127)
    parts = shlex.split(command)
    style = STATE.get("su_style", "dash_c")
    if len(parts) >= 3 and parts[1] == "-c" and style == "dash_c":
        inner = shlex.split(parts[2])
    elif len(parts) >= 3 and parts[1] == "0" and style == "uid":
        inner = parts[2:]
    else:
        print("su: invalid uid/gid '-c'")
        raise SystemExit(1)
    if inner == ["id"]:
        print("uid=0(root) gid=0(root) groups=0(root) context=u:r:su:s0")
        return
    handle_shell(inner, as_root=True)


def handle_shell(rest: list[str], as_root: bool = False) -> None:
    if not rest:
        print("")
        return
    if len(rest) == 1 and rest[0].startswith("su "):
        handle_su(rest[0])
        return
    command = rest[0]
    if command == "getprop":
        if len(rest) > 1:
            print(prop(rest[1]))
        else:
            for name in sorted(STATE.get("props_extra", {})):
                print(f"[{name}]: [{STATE['props_extra'][name]}]")
            for name in (
                "ro.product.manufacturer", "ro.product.brand", "ro.product.model",
                "ro.product.marketname", "ro.build.version.release", "ro.build.version.sdk",
                "ro.build.display.id", "ro.config.low_ram",
            ):
                print(f"[{name}]: [{prop(name)}]")
        return
    if command == "pm" and len(rest) > 1 and rest[1] == "list" and len(rest) > 2 and rest[2] == "packages":
        pm_list(rest[3:])
        return
    if command == "pm" and len(rest) > 1 and rest[1] == "list" and len(rest) > 2 and rest[2] == "users":
        print("Users:")
        print("\tUserInfo{0:Owner:13} running")
        return
    if command == "pm" and len(rest) > 1 and rest[1] in {"uninstall", "disable-user", "enable", "hide", "unhide", "revoke", "grant"}:
        action = rest[1]
        args = [token for token in rest[2:] if token not in {"--user", "0"}]
        package = args[-1] if args else ""
        installed = STATE.setdefault("installed", [])
        disabled = STATE.setdefault("disabled", [])
        hidden = STATE.setdefault("hidden", [])
        if not as_root and action in {"disable-user", "enable"} and package in STATE.get("refuse_disable", []):
            print(f"Exception occurred while executing '{action}':")
            print(f"java.lang.SecurityException: Shell cannot change component state for {package}")
            raise SystemExit(1)
        if not as_root and action == "uninstall" and package in STATE.get("refuse_uninstall", []):
            print("Failure [DELETE_FAILED_DEVICE_POLICY_MANAGER]")
            raise SystemExit(1)
        if action == "uninstall":
            if package in installed:
                installed.remove(package)
                save()
                print("Success")
            else:
                print("Failure [not installed for 0]")
                raise SystemExit(1)
        elif action == "disable-user":
            if package not in installed:
                print("Error: package not installed")
                raise SystemExit(1)
            if package not in disabled:
                disabled.append(package)
            save()
            print(f"Package {package} new state: disabled-user")
        elif action == "enable":
            if package in disabled:
                disabled.remove(package)
            save()
            print(f"Package {package} new state: enabled")
        elif action == "hide":
            if package not in hidden:
                hidden.append(package)
            save()
            print("new hidden state: true")
        elif action == "unhide":
            if package in hidden:
                hidden.remove(package)
            save()
            print("new hidden state: false")
        elif action in {"revoke", "grant"}:
            package = args[0] if len(args) >= 2 else package
            revoked = STATE.setdefault("revoked", [])
            if action == "revoke" and package not in revoked:
                revoked.append(package)
            if action == "grant" and package in revoked:
                revoked.remove(package)
            save()
            print("")
        return
    if command == "pm" and len(rest) > 1 and rest[1] in {"set-permission-flags", "clear-permission-flags"}:
        print("")
        return
    if command == "settings" and len(rest) > 2 and rest[1] == "get":
        settings_get(rest[2], rest[3] if len(rest) > 3 else "")
        return
    if command == "settings" and len(rest) > 3 and rest[1] == "delete":
        STATE.setdefault("settings", {}).pop(rest[3], None)
        save()
        print("Deleted 1 rows")
        return
    if command == "settings" and len(rest) > 4 and rest[1] == "put":
        STATE.setdefault("settings", {})[rest[3]] = rest[4]
        save()
        print("")
        return
    if command == "dumpsys" and len(rest) > 1:
        topic = rest[1]
        if topic == "device_policy":
            print("Device Owner: none")
            print("Profile Owner: none")
            return
        if topic == "webviewupdate":
            print(f"Current WebView package (name, version): ({STATE.get('webview', 'com.google.android.webview')}, 120.0.0)")
            return
        if topic == "meminfo":
            print("Total RAM: 8,000,000K (status normal)")
            print(" Free RAM: 2,000,000K")
            print(" Used RAM: 6,000,000K")
            print("Total PSS by process:")
            print("    120,000K: com.facebook.katana (pid 123)")
            print("     50,000K: com.android.chrome (pid 456)")
            print("")
            return
        if topic == "diskstats":
            packages = STATE.get("installed", [])
            sizes = [104857600 if name == "com.facebook.katana" else 52428800 for name in packages]
            data = [52428800 for _ in packages]
            cache = [1048576 for _ in packages]
            print('Package Names: [' + ", ".join(f'"{name}"' for name in packages) + "]")
            print("App Sizes: [" + ", ".join(str(value) for value in sizes) + "]")
            print("App Data Sizes: [" + ", ".join(str(value) for value in data) + "]")
            print("Cache Sizes: [" + ", ".join(str(value) for value in cache) + "]")
            return
        if topic == "battery":
            print("Current Battery Service state:")
            print("  level: 80")
            print("  temperature: 310")
            print("  status: 2")
            print("  health: 2")
            return
        if topic == "package":
            if len(rest) > 2 and rest[2] == "dexopt":
                for name in STATE.get("installed", []):
                    print(f"[{name}]: status=verified")
                return
            if len(rest) > 2:
                package = rest[2]
                granted = package not in STATE.get("revoked", [])
                print(f"android.permission.POST_NOTIFICATIONS: granted={str(granted).lower()}")
                return
            print("")
            return
        if topic == "activity":
            print("")
            return
        print("")
        return
    if command == "df":
        print("Filesystem 1K-blocks Used Available Use% Mounted on")
        print("/dev/block/dm-0 100000000 50000000 50000000 50% /data")
        return
    if command == "uptime":
        print(" 12:00:00 up 10 min, 0 users, load average: 1.0, 0.9, 0.8")
        return
    if command == "cat" and len(rest) > 1 and rest[1] == "/proc/uptime":
        print(f"{STATE.get('uptime', 900.0)} 100.00")
        return
    if command == "appops" or (command == "cmd" and len(rest) > 1 and rest[1] == "appops"):
        args = rest[2:] if command == "cmd" else rest[1:]
        if args and args[0] == "get" and len(args) >= 3:
            print(f"{args[2]}: {appops_value(args[1], args[2])}")
        elif args and args[0] == "set" and len(args) >= 4:
            STATE.setdefault("appops", {})[f"{args[1]}|{args[2]}"] = args[3]
            save()
            print("")
        else:
            print("")
        return
    if command == "am" and len(rest) > 1 and rest[1] == "get-standby-bucket":
        package = rest[2]
        print(STATE.setdefault("buckets", {}).get(package, "10"))
        return
    if command == "am" and len(rest) > 1 and rest[1] == "set-standby-bucket":
        STATE.setdefault("buckets", {})[rest[2]] = rest[3]
        save()
        print("")
        return
    if command == "am" and len(rest) > 1 and rest[1] == "force-stop":
        print("")
        return
    if command == "am" and len(rest) > 1 and rest[1] == "start":
        print("Starting: Intent")
        print("Status: ok")
        print("TotalTime: 250")
        print("WaitTime: 260")
        return
    if command == "cmd" and len(rest) > 1 and rest[1] == "package":
        action = rest[2] if len(rest) > 2 else ""
        if action == "resolve-activity":
            if "android.intent.category.HOME" in rest:
                print("priority=0 preferredOrder=0 match=0x108000 specificIndex=-1 isDefault=true")
                print("com.android.launcher3/.Launcher")
            elif "android.intent.category.LAUNCHER" in rest:
                package = rest[-1]
                if package in STATE.get("installed", []):
                    print("priority=0 preferredOrder=0 match=0x108000 specificIndex=-1 isDefault=true")
                    print(f"{package}/.Main")
                else:
                    print("No activity found")
            else:
                print("")
            return
        if action == "bg-dexopt-job":
            STATE["dexopt_runs"] = STATE.get("dexopt_runs", 0) + 1
            save()
            print("Success")
            return
        if action == "install-existing":
            package = rest[-1]
            sources = set(STATE.get("system", [])) | set(STATE.get("downloaded", []))
            installed = STATE.setdefault("installed", [])
            if package in sources and package not in installed:
                installed.append(package)
                save()
                print(f"Package {package} installed for user: 0")
            else:
                print(f"Package {package} installed for user: 0")
            return
        print("")
        return
    if command == "cmd" and len(rest) > 1 and rest[1] == "role":
        role = rest[-1]
        holders = {
            "android.app.role.DIALER": STATE.get("dialer", "com.google.android.dialer"),
            "android.app.role.SMS": STATE.get("sms", "com.google.android.apps.messaging"),
            "android.app.role.BROWSER": "com.android.chrome",
        }
        print(holders.get(role, ""))
        return
    if command == "reboot":
        STATE["booted"] = True
        save()
        print("rebooting")
        return
    if command == "dumpsys":
        print("")
        return
    print("")


def main() -> int:
    args = sys.argv[1:]
    if args[:2] == ["-s", STATE.get("serial", "FAKE123")]:
        args = args[2:]
    if not args:
        print("")
        return 0
    command = args[0]
    if command == "version":
        print("Android Debug Bridge version 1.0.41")
        return 0
    if command == "devices":
        print("List of devices attached")
        print(f"{STATE.get('serial', 'FAKE123')}\tdevice product:panther model:Pixel_7 device:panther transport_id:1")
        print("")
        return 0
    if command == "start-server":
        return 0
    if command == "wait-for-device":
        return 0
    if command == "shell":
        handle_shell(args[1:])
        return 0
    print("")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
