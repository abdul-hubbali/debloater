"""Shared fixtures for the tests. Not named test_* so discovery skips it."""

from __future__ import annotations


def uad(description: str, removal: str = "Recommended", list_name: str = "Oem",
        needed_by: list[str] | None = None, dependencies: list[str] | None = None,
        labels: list[str] | None = None) -> dict:
    return {
        "description": description,
        "removal": removal,
        "list": list_name,
        "neededBy": needed_by or [],
        "dependencies": dependencies or [],
        "labels": labels or [],
    }


def make_scan(packages: list[str], downloaded: list[str] | None = None,
              disabled: list[str] | None = None) -> dict:
    downloaded = downloaded or []
    disabled = disabled or []
    return {
        "device": {
            "manufacturer": "Google",
            "brand": "google",
            "model": "Pixel 7",
            "market_name": "Pixel 7",
            "android": "13",
            "sdk": 33,
            "build": "TQ3A.230805.001",
            "skin": "Android",
            "skin_key": "generic",
            "carrier": "",
            "low_ram": False,
        },
        "management": {"managed": False, "owners": [], "admins": []},
        "other_users": [],
        "counts": {
            "installed": len(packages),
            "system": len(packages) - len(downloaded),
            "downloaded": len(downloaded),
            "disabled": len(disabled),
        },
        "packages": {
            name: {
                "path": f"/data/app/{name}/base.apk" if name in downloaded else f"/system/app/{name}.apk",
                "system": name not in downloaded,
                "downloaded": name in downloaded,
                "disabled": name in disabled,
            }
            for name in packages
        },
        "protected": {},
        "settings": {"wifi_scan_always_enabled": "1", "ble_scan_always_enabled": "1"},
        "measurements": {
            "df": {"used_mb": 50000.0, "free_mb": 50000.0, "total_mb": 100000.0},
            "meminfo": {"total_mb": 8000.0, "free_mb": 2000.0, "used_mb": 6000.0, "pss_mb": {}},
            "diskstats": {},
            "uptime": 900.0,
            "battery": {"level": 80},
            "dexopt": {"verified": 2},
        },
        "blocked": None,
    }


def core_uad() -> dict[str, dict]:
    return {
        "com.facebook.katana": uad("Facebook. A preinstalled social network app.", list_name="Misc"),
        "com.facebook.appmanager": uad("Facebook App Manager. Updates preinstalled apps.", list_name="Misc"),
        "com.sec.android.app.samsungapps": uad("Samsung Galaxy Store. An app store.", list_name="Oem"),
        "com.samsung.android.dynamiclock": uad("Samsung Wallpaper services. Lock-screen stories and ads.", list_name="Oem"),
        "com.miui.msa.global": uad("MSA. Xiaomi advertising service.", list_name="Oem"),
        "com.netflix.mediaclient": uad("Netflix. Streaming video on demand.", list_name="Misc"),
        "com.example.notes": uad("Notes. A notes and reminders app.", list_name="Misc"),
        "com.example.logger": uad("Logger. A test and logging tool for developers.", removal="Advanced"),
        "com.example.expert": uad("Expert service. Uncommon system feature.", removal="Expert"),
        "com.example.advanced": uad("Advanced service. Rarely used connectivity helper.", removal="Advanced"),
        "com.example.shared": uad("Shared library. Used by another app.", needed_by=["com.example.keep"]),
        "com.example.unsafe": uad("Unsafe component. Never remove.", removal="Unsafe"),
        "com.gameloft.android.GloftANPH": uad("Preinstalled game with offers.", list_name="Misc"),
        "com.android.chrome": uad("Chrome. The browser.", list_name="Oem"),
        "com.android.settings": uad("Settings. The system settings app."),
        "com.google.android.youtube": uad("YouTube. Video streaming app.", list_name="Misc"),
        "com.google.android.apps.photos": uad("Google Photos. Photo gallery and backup."),
        "com.google.android.apps.messaging": uad("Messages. SMS and messaging app."),
        "com.google.android.dialer": uad("Phone. The dialer app."),
        "com.android.launcher3": uad("Launcher. The home screen."),
        "com.google.android.inputmethod.latin": uad("Gboard. The keyboard."),
        "com.google.android.webview": uad("Android System WebView. Renders web content."),
        "com.android.vending": uad("Google Play Store. Installs apps."),
        "com.google.android.gms": uad("Google Play services. Core Google services."),
    }


def plan_fixture():
    from debloater.catalog import build_plan

    packages = list(core_uad()) + ["com.example.keep", "com.unknown.package"]
    downloaded = ["com.netflix.mediaclient", "com.example.notes"]
    scan = make_scan(packages, downloaded=downloaded)
    catalog = core_uad()
    plan = build_plan(scan, catalog, {"count": len(catalog), "source": "test"})
    return scan, catalog, plan
