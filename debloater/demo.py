"""A read-only sample phone used by `--demo`.

The demo never starts adb and never changes anything. It exists so people can
look at the review screen, the safety labels and the report layout before
connecting a real phone.
"""

from __future__ import annotations

from .catalog import build_plan


def _uad(description: str, removal: str = "Recommended", list_name: str = "Oem",
         needed_by: list[str] | None = None) -> dict:
    return {
        "description": description,
        "removal": removal,
        "list": list_name,
        "neededBy": needed_by or [],
        "dependencies": [],
        "labels": [],
    }


PROTECTED = {
    "com.sec.android.app.launcher": "the home screen",
    "com.samsung.android.honeyboard": "the keyboard",
    "com.samsung.android.dialer": "the dialer",
    "com.samsung.android.messaging": "the SMS app",
    "com.android.chrome": "the default browser",
    "com.google.android.webview": "the WebView",
    "com.android.vending": "Google Play Store",
    "com.google.android.gms": "Google Play services",
    "com.android.settings": "system settings",
    "com.sec.android.app.camera": "the camera",
    "com.sec.android.gallery3d": "the gallery",
}

SYSTEM_PACKAGES = list(PROTECTED) + [
    "com.samsung.android.dynamiclock",
    "com.sec.android.app.samsungapps",
    "com.samsung.android.mapsagent",
    "com.samsung.android.omcagent",
    "com.samsung.android.stplatform",
    "com.facebook.katana",
    "com.facebook.appmanager",
    "com.facebook.services",
    "com.gameloft.android.GloftANPH",
    "com.google.android.youtube",
    "com.google.android.apps.photos",
    "com.google.android.apps.maps",
    "com.google.android.gm",
    "com.google.android.apps.docs",
    "com.google.android.apps.wellbeing",
    "com.google.android.deskclock",
    "com.google.android.calendar",
    "com.example.logger",
    "com.example.advanced",
    "com.example.expert",
    "com.example.shared",
    "com.example.keep",
    "com.unknown.package",
]

DOWNLOADED_PACKAGES = [
    "com.netflix.mediaclient",
    "com.spotify.music",
    "com.example.notes",
]

UAD = {
    "com.samsung.android.dynamiclock": _uad("Samsung Wallpaper services. Lock-screen stories and ads."),
    "com.sec.android.app.samsungapps": _uad("Samsung Galaxy Store. An app store."),
    "com.samsung.android.mapsagent": _uad("Samsung promotional content agent."),
    "com.samsung.android.omcagent": _uad("Samsung promotional content agent."),
    "com.samsung.android.stplatform": _uad("Samsung promotional content platform."),
    "com.facebook.katana": _uad("Facebook. A preinstalled social network app.", list_name="Misc"),
    "com.facebook.appmanager": _uad("Facebook App Manager. Updates preinstalled apps.", list_name="Misc"),
    "com.facebook.services": _uad("Facebook Services. Background services for Facebook apps.", list_name="Misc"),
    "com.gameloft.android.GloftANPH": _uad("Asphalt Nitro. A preinstalled game.", list_name="Misc"),
    "com.google.android.youtube": _uad("YouTube. Video streaming app.", list_name="Misc"),
    "com.google.android.apps.photos": _uad("Google Photos. Photo gallery and backup."),
    "com.google.android.apps.maps": _uad("Google Maps. Maps and navigation."),
    "com.google.android.gm": _uad("Gmail. Email client."),
    "com.google.android.apps.docs": _uad("Google Drive. Cloud storage."),
    "com.google.android.apps.wellbeing": _uad("Digital Wellbeing. Screen-time tools."),
    "com.google.android.deskclock": _uad("Clock. Alarms, timers and world clock."),
    "com.google.android.calendar": _uad("Calendar. Schedule and events."),
    "com.example.logger": _uad("Logger. A test and logging tool for developers.", removal="Advanced"),
    "com.example.advanced": _uad("Advanced service. Rarely used connectivity helper.", removal="Advanced"),
    "com.example.expert": _uad("Expert service. Uncommon system feature.", removal="Expert"),
    "com.example.shared": _uad("Shared library. Used by the notes app.", needed_by=["com.example.keep"]),
    "com.netflix.mediaclient": _uad("Netflix. Streaming video on demand.", list_name="Misc"),
    "com.spotify.music": _uad("Spotify. Music streaming.", list_name="Misc"),
    "com.example.notes": _uad("Notes. A notes and reminders app.", list_name="Misc"),
    "com.android.chrome": _uad("Chrome. The browser."),
    "com.android.settings": _uad("Settings. The system settings app."),
    "com.samsung.android.dialer": _uad("Phone. The dialer app."),
    "com.samsung.android.messaging": _uad("Messages. SMS and messaging app."),
    "com.sec.android.app.launcher": _uad("One UI Home. The home screen."),
    "com.samsung.android.honeyboard": _uad("Samsung Keyboard. The keyboard."),
    "com.google.android.webview": _uad("Android System WebView. Renders web content."),
    "com.android.vending": _uad("Google Play Store. Installs apps."),
    "com.google.android.gms": _uad("Google Play services. Core Google services."),
    "com.sec.android.app.camera": _uad("Camera. The camera app."),
    "com.sec.android.gallery3d": _uad("Gallery. The photo gallery."),
}


def demo_scan() -> dict:
    all_packages = SYSTEM_PACKAGES + DOWNLOADED_PACKAGES
    downloaded = set(DOWNLOADED_PACKAGES)
    packages = {
        name: {
            "path": f"/data/app/{name}/base.apk" if name in downloaded else f"/system/app/{name}.apk",
            "system": name not in downloaded,
            "downloaded": name in downloaded,
            "disabled": False,
        }
        for name in all_packages
    }
    return {
        "device": {
            "manufacturer": "Samsung",
            "brand": "samsung",
            "model": "SM-S911B",
            "market_name": "Galaxy S23",
            "android": "14",
            "sdk": 34,
            "build": "UP1A.231005.007",
            "skin": "Samsung One UI 6.0",
            "skin_key": "samsung",
            "carrier": "Demo Carrier",
            "low_ram": False,
        },
        "management": {"managed": False, "owners": [], "admins": []},
        "other_users": [],
        "counts": {
            "installed": len(all_packages),
            "system": len(SYSTEM_PACKAGES),
            "downloaded": len(DOWNLOADED_PACKAGES),
            "disabled": 0,
        },
        "packages": packages,
        "protected": PROTECTED,
        "settings": {"wifi_scan_always_enabled": "1", "ble_scan_always_enabled": "1",
                     "window_animation_scale": "1.0", "transition_animation_scale": "1.0",
                     "animator_duration_scale": "1.0"},
        "measurements": {
            "df": {"used_mb": 88123.0, "free_mb": 37555.0, "total_mb": 125678.0},
            "meminfo": {"total_mb": 7800.0, "free_mb": 2100.0, "used_mb": 5700.0, "pss_mb": {}},
            "diskstats": {},
            "uptime": 1450.0,
            "battery": {"level": 76},
            "dexopt": {"verified": 28, "speed-profile": 61},
        },
        "blocked": None,
        "demo": True,
        "raw_files": [],
    }


def demo_plan() -> dict:
    scan = demo_scan()
    meta = {"count": len(UAD), "source": "demo", "updated": "", "error": "", "url": ""}
    plan = build_plan(scan, UAD, meta)
    plan["demo"] = True
    return plan
