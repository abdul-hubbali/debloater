"""Package knowledge, safety rules and review-plan construction.

The rules mirror the community debloat prompt by Beebom and UAD-ng, but the
tool makes every decision locally: no AI, no chat, no guessing. Unknown
packages are never offered.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Iterable

from .parsers import first_sentence, uad_name

# ---------------------------------------------------------------------------
# Brand and manual guidance
# ---------------------------------------------------------------------------

SKIN_PROPS = (
    ("oneui", "Samsung One UI", ("ro.build.version.oneui",)),
    ("hyperos", "Xiaomi HyperOS", ("ro.mi.os.version.name",)),
    ("miui", "Xiaomi MIUI", ("ro.miui.ui.version.name",)),
    ("coloros", "OPPO / realme / OnePlus ColorOS", ("ro.build.version.oplusrom.display", "ro.build.version.opporom", "ro.build.version.realmeui")),
    ("vivo", "vivo Funtouch / OriginOS / vOS", ("ro.vivo.os.name", "ro.vivo.os.version")),
    ("honor", "Honor MagicOS", ("ro.build.version.magic",)),
    ("huawei", "Huawei EMUI", ("ro.build.version.emui",)),
    ("oxygen", "OnePlus OxygenOS", ("ro.oxygen.version",)),
)

GLANCE_PATHS = {
    "samsung": "Settings > Lock screen > Wallpaper services > choose None (Glance on Samsung is listed there)",
    "xiaomi": "Settings > Lock screen > Glance (or Wallpaper carousel) > turn it off",
    "oppo": "Settings > Wallpapers & style (or Lock screen) > Lock screen magazine (or Glance) > turn it off, then choose a normal wallpaper",
    "vivo": "Settings > Wallpaper & style (or Lock screen) > Lock screen poster (or Glance) > turn it off, then choose a normal wallpaper",
    "motorola": "Settings > Lock screen (or Wallpaper) > Glance > turn it off",
    "nothing": "Settings > Lock screen (or Wallpaper) > Glance > turn it off",
    "huawei": "Settings > Home screen & wallpaper > Magazine > turn it off",
    "honor": "Settings > Home screen & wallpaper > Magazine > turn it off",
    "transsion": "Settings > Lock screen > Magazine / Wallpaper > turn it off",
    "generic": "Settings > Lock screen > stories or magazine feed > turn it off, then choose a normal wallpaper",
}

BRAND_TIPS = {
    "samsung": [
        ("Stop Samsung recommendations", "Settings > search for Customization Service > turn it off; Galaxy Store > Settings > turn off marketing notifications"),
        ("Galaxy Store", "If Samsung Pay is installed, Galaxy Store is only muted (notifications and background activity), because Samsung Pay needs it. If Samsung Pay is not installed, Galaxy Store is disabled."),
    ],
    "xiaomi": [
        ("Stop MIUI ads", "In Security, Themes, File Manager, Music, Downloads and Mi Browser, open each app's Settings and turn off 'Receive recommendations' or 'Online content'."),
        ("Check MSA", "If com.miui.msa.global is still installed, turn it off under Settings > search for 'Authorization & revocation'."),
        ("Install scan ads", "Security > Settings > turn off 'Receive recommendations'."),
    ],
    "oppo": [
        ("Stop home-screen suggestions", "Long-press the home screen > Home screen settings > turn off App suggestions; delete Hot Apps and Hot Games folders."),
        ("Stop recommendations", "Settings > Additional settings > Get recommendations > off (may also be under Privacy > Ads & privacy). Search Settings for 'recommendations'."),
        ("Install-time ad page", "Settings > search for App Market > turn off the install recommendation switch, or open App Market > Settings."),
    ],
    "vivo": [
        ("V-Appstore tiles", "Open V-Appstore > Manage > gear icon > turn off 'Create Apps on the home screen' and 'Create Games on the home screen'."),
        ("Install-time ads", "i Manager > Settings > turn off the installation security check recommendations. Search Settings for 'recommend'."),
        ("Notification nagging", "In V-Appstore and vivo Browser, open their Settings and turn off push and recommendations."),
    ],
    "motorola": [
        ("Games folder", "The Games folder is filled with shortcuts that are not installed. Long-press the folder and remove it. Do not tap 'Agree and continue' on Moto Smart Feed's recommendation pop-up."),
        ("Moto recommendations", "If Smart Feed remains, long-press its home-screen folder and remove it."),
    ],
    "huawei": [
        ("Huawei recommendations", "Settings > Home screen & wallpaper > turn off Magazine; AppGallery > Settings > turn off recommendations."),
    ],
    "honor": [
        ("Honor recommendations", "Settings > Home screen & wallpaper > turn off Magazine; App Market > Settings > turn off recommendations."),
    ],
    "transsion": [
        ("Transsion recommendations", "Open Palm Store and the built-in browser Settings and turn off push notifications and recommendations."),
    ],
    "generic": [
        ("Stop recommendations", "Search Settings for 'recommendations' or 'ads' and turn off what you find."),
    ],
}

GENERIC_MANUAL = [
    ("Remove animations", "Settings > Accessibility > Remove animations", "Makes the phone feel faster and stays on after Developer options is turned off."),
    ("Review autostart", "Settings > search for Autostart (or Startup manager)", "Stop rarely used apps from starting themselves."),
    ("Check background battery use", "Settings > Apps > [app] > Battery > Restricted", "For apps you do not need running in the background."),
    ("Finish safely", "Settings > Developer options > turn off USB debugging and Developer options", "Banking and UPI apps often refuse to open while Developer options is on. Turn USB debugging back on only when you need the undo file."),
]


def detect_brand(props: dict[str, str]) -> dict:
    manufacturer = (props.get("ro.product.manufacturer") or "").strip()
    brand = (props.get("ro.product.brand") or "").strip()
    model = (props.get("ro.product.model") or "").strip()
    market = (props.get("ro.product.marketname") or props.get("ro.vendor.oplus.market.name") or "").strip()
    opts = f"{manufacturer} {brand}".lower()
    skin = ""
    skin_key = "generic"
    for key, label, prop_names in SKIN_PROPS:
        for prop in prop_names:
            value = (props.get(prop) or "").strip()
            if value:
                skin = f"{label} {value}"
                skin_key = key
                break
        if skin:
            break
    if skin_key == "generic":
        if "samsung" in opts or "one ui" in (props.get("ro.build.display.id") or "").lower():
            skin_key = "samsung"
        elif "xiaomi" in opts or "redmi" in opts or "poco" in opts:
            skin_key = "xiaomi"
        elif any(word in opts for word in ("oppo", "realme", "oneplus")):
            skin_key = "oppo"
        elif any(word in opts for word in ("vivo", "iqoo")):
            skin_key = "vivo"
        elif "motorola" in opts:
            skin_key = "motorola"
        elif "huawei" in opts:
            skin_key = "huawei"
        elif "honor" in opts:
            skin_key = "honor"
        elif any(word in opts for word in ("tecno", "infinix", "itel", "transsion")):
            skin_key = "transsion"
        elif "nothing" in opts:
            skin_key = "nothing"
    carrier = (props.get("gsm.sim.operator.alpha") or props.get("gsm.operator.alpha") or "").strip(" ,")
    try:
        sdk = int((props.get("ro.build.version.sdk") or "0").strip())
    except ValueError:
        sdk = 0
    if not sdk:
        release = (props.get("ro.build.version.release") or "").strip()
        mapping = {"5.0": 21, "5.1": 22, "6": 23, "7.0": 24, "7.1": 25, "8.0": 26, "8.1": 27,
                   "9": 28, "10": 29, "11": 30, "12": 31, "12L": 32, "13": 33, "14": 34,
                   "15": 35, "16": 36, "17": 37}
        sdk = mapping.get(release, 0)
    return {
        "manufacturer": manufacturer,
        "brand": brand,
        "model": model,
        "market_name": market,
        "android": (props.get("ro.build.version.release") or "").strip(),
        "sdk": sdk,
        "build": (props.get("ro.build.display.id") or "").strip(),
        "skin": skin,
        "skin_key": skin_key,
        "carrier": carrier,
        "low_ram": (props.get("ro.config.low_ram") or "").strip().lower() == "true",
    }


# ---------------------------------------------------------------------------
# Protection rules
# ---------------------------------------------------------------------------

# Exact packages that must never be offered. Roles detected on the phone add
# to this set at scan time.
PROTECTED_EXACT = {
    "com.android.vending", "com.google.android.gms", "com.google.android.gsf",
    "com.android.webview", "com.google.android.webview", "com.android.settings",
    "com.android.systemui", "com.android.phone", "com.android.server.telecom",
    "com.android.incallui", "com.android.dialer", "com.google.android.dialer",
    "com.android.mms", "com.android.messaging", "com.google.android.apps.messaging",
    "com.android.launcher3", "com.google.android.apps.nexuslauncher",
    "com.samsung.android.app.launcher", "com.miui.home", "com.bbk.launcher2",
    "com.oppo.launcher", "com.coloros.launcher", "com.motorola.launcher3",
    "com.motorola.launcherconfig", "com.android.camera", "com.android.camera2",
    "com.google.android.GoogleCamera", "com.android.gallery3d",
    "com.android.keyguard",
    "com.google.android.setupwizard", "com.android.provision",
    "com.android.packageinstaller", "com.google.android.packageinstaller",
    "com.android.permissioncontroller", "com.google.android.permissioncontroller",
    "com.android.shell", "com.android.emergency",
    "com.android.cellbroadcastreceiver", "com.android.cellbroadcastservice",
    "com.android.stk", "com.android.bluetooth", "com.android.nfc",
    "com.android.wifi.resources", "com.android.wallpaper",
    "com.android.wallpaperbackup", "com.android.wallpapercropper",
    "com.google.android.apps.wallpaper", "com.android.providers.settings",
    "com.android.providers.contacts", "com.android.providers.telephony",
    "com.android.providers.media", "com.android.providers.downloads",
    "com.android.providers.calendar", "com.android.providers.userdictionary",
    "com.android.inputmethod.latin", "com.google.android.inputmethod.latin",
    "com.samsung.android.honeyboard",
    "com.google.android.apps.messaging", "com.android.chrome",
    "com.android.documentsui", "com.android.contacts", "com.google.android.contacts",
    "com.android.phone", "com.android.server.telecom", "com.android.calllogbackup",
    "com.android.managedprovisioning", "com.android.DeviceAsWebcam",
}

PROTECTED_PATTERNS = [
    r"\.(telephony|telecom|incallui|dialer|mms|messaging|contacts|sim|ims|cellbroadcast|emergency|sos|radio)$",
    r"\.(telephony|telecom|incallui|dialer|mms|messaging|contacts|sim|ims|cellbroadcast|emergency|sos|radio)\.",
    r"(^|\.)ims($|\.)", r"(^|\.)telephony($|\.)", r"(^|\.)cellbroadcast($|\.)",
    r"updater|ota|fota", r"launcher|(^|\.)home($|\.)",
    r"keyguard|lockscreen|lock_screen", r"camera|gallery",
    r"fingerprint|biometric|faceunlock|face_unlock|iris",
    r"setupwizard|provision|managedprovisioning", r"vending|(^|\.)gms($|\.)|(^|\.)gsf($|\.)",
    r"webview|permissioncontroller|packageinstaller|mainline|adservices|ondevicepersonalization|federatedcompute",
    r"(^|\.)knox($|\.)|devicehealth|findmy|find_my", r"accessibility|(^|\.)a11y($|\.)",
    r"(^|\.)print($|\.)|printspooler", r"overlay|rro", r"(^|\.)framework($|\.)",
    r"settingsui|systemui|(^|\.)shell($|\.)",
    r"simapp|simtoolkit|(^|\.)stk($|\.)", r"(^|\.)wallpaper($|\.)",
    r"(^|\.)bluetooth($|\.)", r"(^|\.)nfc($|\.)", r"wifi.*(service|resource|framework)",
    r"calllog|call_log|callrecorder|call_recorder",
    r"(^|\.)contacts($|\.)", r"(^|\.)mms($|\.)",
    r"(^|\.)settings($|\.)", r"providers\.(settings|telephony|contacts|media|downloads|calendar)",
    r"(^|\.)emergency($|\.)", r"(^|\.)sos($|\.)",
]

# Packages where an explicit feed rule wins over the generic lockscreen guard.
FEED_EXACT = {
    "com.samsung.android.dynamiclock": "Samsung wallpaper services (Glance on Samsung)",
    "com.miui.msa.global": "Xiaomi MSA advertising service",
    "com.miui.systemadsolution": "Xiaomi system ad service",
    "com.miui.systemAdSolution": "Xiaomi system ad service",
    "com.heytap.pictorial": "OPPO / realme lock-screen magazine",
    "com.vivo.magazine": "vivo lock-screen magazine",
    "com.huawei.magazine": "Huawei lock-screen magazine",
    "com.hihonor.magazine": "Honor lock-screen magazine",
    "com.motorola.smartfeed": "Moto Smart Feed (fills the Games folder with ads)",
    "com.transsion.magazineservice": "Transsion lock-screen magazine",
    "com.transsion.magazineservice.hios": "Transsion lock-screen magazine",
    "com.samsung.android.mapsagent": "Samsung promotional content agent",
    "com.samsung.android.omcagent": "Samsung promotional content agent",
    "com.samsung.android.stplatform": "Samsung promotional content platform",
}

FEED_PREFIXES = (
    "com.glance.", "com.inmobi.", "com.taboola.", "com.aura.oobe.",
    "com.ironsource.appcloud.", "com.dti.", "com.transsion.magazineservice.",
    "com.samsung.android.dynamiclock", "com.transsnet.magazine",
)

FEED_NAMES = {
    "glance": "Glance lock-screen stories",
    "pictorial": "Lock-screen magazine",
    "fashiongallery": "Lock-screen fashion gallery",
    "magazine": "Lock-screen magazine",
}

EXCLUDED_FEED_MATCHES = {"com.google.android.apps.magazines", "com.oplus.keyguard.clock.magazine"}

# ---------------------------------------------------------------------------
# Curated knowledge for well-known packages
# ---------------------------------------------------------------------------

GALAXY_STORE = "com.sec.android.app.samsungapps"
# Samsung Pay needs Galaxy Store. If none of these is on the phone, the store can be disabled.
SAMSUNG_PAY_PACKAGES = {"com.samsung.android.spay", "com.samsung.android.spaymini"}

STORES: dict[str, dict] = {
    "com.sec.android.app.samsungapps": {
        "name": "Galaxy Store", "mode": "mute",
        "why": "Samsung Pay needs Galaxy Store, so it is muted instead of removed. (Disabled instead when Samsung Pay is not installed.)"},
    "com.heytap.market": {
        "name": "OPPO App Market", "mode": "disable",
        "why": "Disabled for your user (not uninstalled). Google Play stays. If ColorOS refuses, it is muted instead."},
    "com.oplus.themestore": {
        "name": "OPPO Theme Store", "mode": "disable",
        "why": "Disabled for your user (not uninstalled). Your current theme and wallpaper stay. If ColorOS refuses, it is muted instead."},
    "com.oppo.market": {
        "name": "OPPO App Market", "mode": "disable",
        "why": "Disabled for your user (not uninstalled). Google Play stays. If ColorOS refuses, it is muted instead."},
    "com.vivo.appstore": {
        "name": "V-Appstore", "mode": "disable",
        "why": "Disabled for your user (not uninstalled). Google Play stays. If vivo refuses, it is muted instead."},
    "com.bbk.appstore": {
        "name": "vivo App Store", "mode": "disable",
        "why": "Disabled for your user (not uninstalled). Google Play stays. If vivo refuses, it is muted instead."},
    "com.xiaomi.mipicks": {"name": "GetApps", "mode": "uninstall"},
    "com.xiaomi.market": {"name": "GetApps", "mode": "uninstall"},
    "com.huawei.appmarket": {"name": "AppGallery", "mode": "uninstall"},
    "com.hihonor.appmarket": {"name": "Honor App Market", "mode": "uninstall"},
    "com.indus.appstore": {"name": "Indus Appstore", "mode": "uninstall"},
    "com.indus.appstore.app": {"name": "Indus Appstore", "mode": "uninstall"},
    "com.transsnet.store": {"name": "Palm Store", "mode": "disable"},
    "com.amazon.venezia": {"name": "Amazon Appstore", "mode": "uninstall"},
    "com.android.ld.appstore": {"name": "LD Gaming Appstore", "mode": "uninstall"},
    "com.lenovo.leos.appstore": {"name": "Lenovo App Center", "mode": "uninstall"},
    "com.meizu.mstore": {"name": "Meizu App Store", "mode": "uninstall"},
    "cn.nubia.neostore": {"name": "Nubia App Store", "mode": "uninstall"},
    "ru.vk.store": {"name": "RuStore", "mode": "uninstall"},
    "pl.tmobile.panel": {"name": "MyBox", "mode": "uninstall"},
    "com.rogers.npd.appzone": {"name": "Rogers App Zone", "mode": "uninstall"},
}

# Facebook and Meta apps (preloaded or installed later) are removed for the user.
# If the phone refuses removal, apply.py disables them instead.
META_PREFIXES = ("com.facebook.", "com.meta.")

# Packages the owner asked to have removed. Pre-ticked and offered even though
# they are not in the UAD-ng list.
EXTRA_REMOVE = {
    "com.oplus.tips": "Tips",
    "com.coloros.translate": "ColorOS Translate",
    "com.google.android.safetycore": "Android System SafetyCore",
    "com.google.android.contactkeys": "Android System Key Verifier",
    "wool.match.color.sort.jam.puzzle": "Color Sort Jam (preinstalled game)",
}

# Same list, matched by prefix (any package starting with these).
EXTRA_REMOVE_PREFIXES = {
    "com.fitbit.": "Fitbit",
}


def _extra_remove_name(package: str) -> str | None:
    if package in EXTRA_REMOVE:
        return EXTRA_REMOVE[package]
    for prefix, name in EXTRA_REMOVE_PREFIXES.items():
        if package.startswith(prefix):
            return name
    return None


PARTNER_EXACT = {
    "com.facebook.katana": "Facebook",
    "com.facebook.appmanager": "Facebook App Manager",
    "com.facebook.services": "Facebook Services",
    "com.facebook.system": "Facebook System",
    "com.instagram.android": "Instagram",
    "com.facebook.orca": "Messenger",
    "com.amazon.mShop.android.shopping": "Amazon Shopping",
    "in.amazon.mShop.android.shopping": "Amazon Shopping",
    "com.amazon.appmanager": "Amazon App Manager",
    "com.amazon.avod.thirdpartyclient": "Prime Video",
    "com.spotify.music": "Spotify",
    "com.netflix.mediaclient": "Netflix",
    "com.linkedin.android": "LinkedIn",
    "com.snapchat.android": "Snapchat",
    "com.openai.chatgpt": "ChatGPT",
    "com.flipkart.android": "Flipkart",
    "com.meesho.supply": "Meesho",
    "com.myntra.android": "Myntra",
    "com.dailyhunt": "Dailyhunt",
    "com.josh": "Josh",
    "com.sharechat.app": "ShareChat",
    "com.moj": "Moj",
    "com.eterno": "Josh",
    "com.zhiliaoapp.musically": "TikTok",
    "com.ss.android.ugc.trill": "TikTok",
    "in.startv.hotstar": "JioHotstar",
    "com.jiohotstar": "JioHotstar",
    "com.gameloft.android.GloftANPH": "Preinstalled game",
    "com.mi.global.shop": "Mi Store",
    "com.xiaomi.shop": "Xiaomi Store",
    "com.motorola.brapps": "Motorola App Box",
    "com.motorola.paks": "Moto My Paks",
    "com.motorola.playautoinstallext": "Play Auto Installs",
    "com.dti.motorola": "Digital Turbine",
    "com.motorola.smartfeed": "Moto Smart Feed",
    "com.aura.oobe.motorola": "AppCloud",
    "com.katanlabs.matchballgame": "Preinstalled game",
    "com.oakever.tiletrip": "Preinstalled game",
}

PARTNER_PREFIXES = (
    "com.facebook.", "com.instagram.", "com.amazon.mShop", "in.amazon.mShop",
    "com.dailyhunt.", "com.sharechat.", "com.moj.", "com.josh.",
    "com.zhiliaoapp.", "com.ss.android.ugc.", "com.gameloft.", "com.ea.game.",
    "com.rovio.", "com.king.", "com.zynga.", "com.supercell.", "com.playrix.",
    "com.outfit7.", "com.miniclip.", "com.katanlabs.", "com.oakever.",
    "com.kncbetru.", "com.lgzddt.", "com.aura.oobe.", "com.ironsource.appcloud.",
    "com.dti.", "com.taboola.", "com.glance.", "android.autoinstalls.config.",
    "com.transsion.magazineservice.", "com.motorola.brapps", "com.motorola.paks",
)

PARTNER_DESC = re.compile(
    r"pre[- ]?install|pre[- ]?load|partner|sponsor|advertis|recommend|promot|"
    r"shopping|streaming|video on demand|short video|social network|game|loan",
    re.I,
)

EVERYDAY_EXACT = {
    "com.google.android.apps.maps", "com.google.android.apps.photos",
    "com.google.android.youtube", "com.google.android.gm",
    "com.google.android.calendar", "com.google.android.apps.docs",
    "com.google.android.apps.docs.editors.docs", "com.google.android.apps.nbu.files",
    "com.google.android.apps.wellbeing", "com.google.android.apps.bard",
    "com.google.android.apps.messaging",     "com.google.android.contacts", "com.google.android.apps.youtube.music",
    "com.google.android.apps.recorder", "com.google.android.apps.translate",
    "com.google.android.GoogleCamera", "com.google.android.apps.tachyon",
    "com.android.chrome", "com.android.camera", "com.android.gallery3d",
    "com.android.deskclock", "com.android.calculator2", "com.google.android.calculator",
    "com.android.documentsui", "com.android.contacts", "com.android.music",
    "com.spotify.music", "com.netflix.mediaclient", "com.whatsapp",
    "org.telegram.messenger", "org.thoughtcrime.securesms", "com.viber.voip",
    "com.discord", "com.slack", "com.microsoft.teams", "com.zoom.us",
    "com.google.android.apps.walletnfcrel", "com.google.android.apps.nbu.paisa.user",
    "com.phonepe.app", "net.one97.paytm", "com.dreamplug.androidapp",
    "in.org.npci.upiapp", "com.samsung.android.spay", "com.samsung.android.samsungpass",
    "com.alibaba.aliexpresshd", "com.ubercab", "com.olacabs.customer",
    "com.google.android.apps.authenticator2", "com.microsoft.authenticator",
    "com.samsung.android.app.shealth", "com.google.android.apps.fitness",
    "com.garmin.android.apps.connectmobile", "com.fitbit.FitbitMobile",
    "com.samsung.android.app.watchmanager", "com.samsung.android.smartthings.android",
    "com.android.alarmclock", "com.android.calendar", "com.android.contacts",
    "com.android.email", "com.microsoft.office.outlook", "com.google.android.apps.tasks",
    "com.google.android.keep", "com.miui.notes", "com.miui.calculator",
    "com.miui.weather2", "com.miui.player", "com.miui.gallery", "com.miui.camera",
    "com.coloros.gallery3d", "com.coloros.calculator", "com.coloros.weather2",
    "com.coloros.alarmclock", "com.coloros.note", "com.coloros.filemanager",
    "com.oplus.gallery", "com.oplus.calculator", "com.oplus.weather",
    "com.oplus.alarmclock", "com.oplus.note", "com.oplus.filemanager",
    "com.vivo.gallery", "com.vivo.calculator", "com.vivo.weather",
    "com.vivo.alarmclock", "com.vivo.notes", "com.vivo.filemanager",
    "com.bbk.calendar", "com.vivo.email",
}

EVERYDAY_PATTERNS = [
    r"\.(contacts|dialer|messaging|mms|phone|telecom|sim|ims|telephony)$",
    r"(^|[._-])(whatsapp|telegram|signal|viber|discord|slack|teams|zoom|wechat|line)($|[._-])",
    r"(^|[._-])(bank|banking|upi|bhim|wallet|paytm|phonepe|gpay|googlepay|cred|navi|slice)($|[._-])",
    r"(aadhaar|digilocker|umang|sanchar|mparivahan|(^|[._-])gov($|[._-]))",
    r"(^|[._-])(jio|airtel|vodafone|vi|tmobile|t-mobile|orange|vodacom|mtn)($|[._-])",
    r"(^|[._-])(step|health|fitness|fitbit|wear|watch|sleep|buds)($|[._-])",
    r"(^|[._-])(calculator|calendar|clock|alarm|note|notes|recorder|weather|gallery|camera|filemanager|file.manager|music)($|[._-])",
    r"(^|[._-])(authenticator|password|keepass|bitwarden|1password)($|[._-])",
]

EVERYDAY_DESC = re.compile(
    r"mobile payment|banking|bank app|government|messaging|messenger|step counter|"
    r"fitness|health|weather|calculator|calendar|alarm|gallery|camera|file manager|"
    r"notes|recorder|music player|password manager|authenticator",
    re.I,
)

RARE_DESC = re.compile(
    r"shopping|marketplace|food delivery|restaurant|travel|hotel|booking|"
    r"short video|streaming|video on demand|news|game|gaming|ai assistant|"
    r"chatbot|social network|loan|finance|deal|coupon|wallpaper",
    re.I,
)

RARE_EXCLUDE_DESC = re.compile(
    r"bank|payment|messaging|messenger|fitness|health|step|camera|gallery|keyboard|launcher",
    re.I,
)

TESTLOG_DESC = re.compile(
    r"\btest(ing)?\b|\blog(ging|s)?\b|telemetry|diagnostic|feedback|analytics|"
    r"crash report|bug report|benchmark|factory",
    re.I,
)

CURATED = {
    "com.miui.msa.global": {
        "name": "Xiaomi MSA (ads)", "summary": "Shows ads and promoted apps across MIUI/HyperOS.",
        "lose": "Xiaomi's system ads. Apps and phone features keep working.",
        "affects": "Some Xiaomi apps may show an empty recommendation area."},
    "com.samsung.android.dynamiclock": {
        "name": "Samsung Wallpaper services (Glance)", "summary": "Glance stories and rotating wallpaper ads on the lock screen.",
        "lose": "The lock-screen story feed. A normal wallpaper stays.",
        "affects": "LockStar customization may stop working."},
    "com.vivo.magazine": {
        "name": "vivo Lock-screen poster", "summary": "Stories and ads on the vivo lock screen.",
        "lose": "The lock-screen poster feed. A normal wallpaper stays.",
        "affects": "Nothing else."},
    "com.heytap.pictorial": {
        "name": "OPPO lock-screen magazine", "summary": "Lock-screen magazine stories and ads.",
        "lose": "The magazine feed. A normal wallpaper stays.",
        "affects": "If ColorOS refuses removal, use Settings > Wallpapers & style > Lock screen magazine."},
    "com.motorola.smartfeed": {
        "name": "Moto Smart Feed", "summary": "Fills the Games folder and home screen with ad shortcuts.",
        "lose": "Moto's recommendation feed.",
        "affects": "Remove the leftover Games folder by long-pressing it."},
    "com.miui.systemadsolution": {
        "name": "Xiaomi system ads", "summary": "Serves ads in Xiaomi system apps.",
        "lose": "Xiaomi system advertising.", "affects": "Nothing else."},
    "com.samsung.android.mapsagent": {
        "name": "Samsung promotional agent", "summary": "Downloads promotional content and suggestions.",
        "lose": "Samsung promotions.", "affects": "Nothing else."},
    "com.samsung.android.omcagent": {
        "name": "Samsung OMC agent", "summary": "Promotional content delivery for Samsung apps.",
        "lose": "Samsung promotions.", "affects": "Nothing else."},
    "com.samsung.android.stplatform": {
        "name": "Samsung content platform", "summary": "Promotional and sponsored content platform.",
        "lose": "Samsung sponsored content.", "affects": "Nothing else."},
    "com.sec.android.app.samsungapps": {
        "name": "Galaxy Store", "summary": "Samsung's second app store. It is muted, not removed.",
        "lose": "Store notifications and background activity. The store still opens.",
        "affects": "Samsung Pay keeps working."},
    "com.heytap.market": {
        "name": "OPPO App Market", "summary": "A second app store that sends install suggestions.",
        "lose": "The store is switched off: it will not open, update apps or send notifications. Google Play keeps working.",
        "affects": "Re-enable it from the undo file if you ever need it. If ColorOS refuses to disable it, it is muted instead."},
    "com.vivo.appstore": {
        "name": "V-Appstore", "summary": "vivo's second app store. It is disabled, not removed.",
        "lose": "The store is switched off: it will not open, update apps or send notifications. Google Play keeps working.",
        "affects": "Re-enable it from the undo file if you ever need it. If vivo refuses to disable it, it is muted instead."},
    "com.xiaomi.mipicks": {
        "name": "GetApps", "summary": "Xiaomi's second app store. Google Play stays.",
        "lose": "This store. Google Play keeps working.",
        "affects": "Nothing else."},
    "com.indus.appstore": {
        "name": "Indus Appstore", "summary": "A second app store that sends app suggestions.",
        "lose": "This store. Google Play keeps working.", "affects": "Nothing else."},
    "com.facebook.appmanager": {
        "name": "Facebook App Manager", "summary": "Updates preinstalled Facebook apps in the background.",
        "lose": "Background updates for Facebook apps.", "affects": "Facebook itself still opens."},
    "com.facebook.services": {
        "name": "Facebook Services", "summary": "Background service for preinstalled Facebook apps.",
        "lose": "This background service.", "affects": "Facebook apps still open if installed."},
    "com.amazon.mShop.android.shopping": {
        "name": "Amazon Shopping (preinstalled)", "summary": "Preinstalled shopping app and its promotions.",
        "lose": "The app and its local data. Reinstall it from Play Store if needed.",
        "affects": "Your Amazon account and orders stay online."},
}

# ---------------------------------------------------------------------------
# Plan construction
# ---------------------------------------------------------------------------


@dataclass
class Section:
    key: str
    title: str
    note: str = ""
    groups: dict[str, list[dict]] = field(default_factory=dict)

    def add(self, group: str, item: dict) -> None:
        self.groups.setdefault(group, []).append(item)

    def as_dict(self, order: Iterable[str]) -> dict:
        groups = []
        for title in order:
            items = self.groups.get(title)
            if items:
                groups.append({"title": title, "items": items})
        for title, items in self.groups.items():
            if title not in order and items:
                groups.append({"title": title, "items": items})
        return {"key": self.key, "title": self.title, "note": self.note, "groups": groups}


GROUP_ORDER = [
    "Lock-screen stories and ads",
    "Ad services and pop-ups",
    "App stores",
    "Facebook and Meta",
    "Your removal list",
    "Recommended",
    "Test tools and logs",
    "Advanced",
    "Expert (disable only)",
    "Partner preloads",
    "Apps you may use",
    "Rarely used apps",
    "Background scanning",
]


def _matches(package: str, patterns: Iterable[str]) -> bool:
    return any(re.search(pattern, package, re.I) for pattern in patterns)


def _feed_match(package: str) -> str | None:
    if package in EXCLUDED_FEED_MATCHES:
        return None
    if package in FEED_EXACT:
        return FEED_EXACT[package]
    lowered = package.lower()
    for prefix in FEED_PREFIXES:
        if lowered.startswith(prefix.lower()):
            return "Advertising or lock-screen feed package"
    for token, label in FEED_NAMES.items():
        if token in lowered:
            return label
    return None


def _is_everyday(package: str, meta: dict | None, downloaded: bool) -> bool:
    if package in EVERYDAY_EXACT:
        return True
    if _matches(package, EVERYDAY_PATTERNS):
        return True
    if meta and meta.get("list") == "Carrier":
        return True
    description = (meta or {}).get("description", "")
    if EVERYDAY_DESC.search(description):
        return True
    return False


def _is_partner(package: str, meta: dict | None) -> bool:
    if package in PARTNER_EXACT:
        return True
    if package.startswith(PARTNER_PREFIXES):
        return True
    if meta:
        description = meta.get("description", "")
        if PARTNER_DESC.search(description) and meta.get("list") in {"Misc", "Oem", "Carrier"}:
            return True
    return False


def _clean_description(text: str, limit: int = 520) -> str:
    text = re.sub(r"https?://\S+", "", text or "")
    text = re.sub(r"(?im)^\s*note\s*:.*$", "", text)
    text = re.sub(r"\s+", " ", text).strip()
    if len(text) > limit:
        text = text[: limit - 1].rstrip() + "…"
    return text


def _name_for(package: str, meta: dict | None) -> str:
    curated = CURATED.get(package)
    if curated:
        return curated["name"]
    if package in PARTNER_EXACT:
        return PARTNER_EXACT[package]
    description = (meta or {}).get("description", "")
    return uad_name(package, description)


def protected_reason(package: str, protected: dict[str, str]) -> str | None:
    if package in protected:
        return protected[package]
    if package in PROTECTED_EXACT:
        return "core Android, Google or OEM system component"
    if _matches(package, PROTECTED_PATTERNS):
        return "a core phone feature or system component"
    return None


def build_plan(scan: dict, uad: dict[str, dict], uad_meta: dict) -> dict:
    """Turn a scan into the review sections shown in the browser."""
    packages: dict[str, dict] = scan["packages"]
    protected: dict[str, str] = scan.get("protected", {})
    installed = set(packages)
    downloaded = {pkg for pkg, info in packages.items() if info.get("downloaded")}
    already_off = {pkg for pkg, info in packages.items() if info.get("disabled")}
    sdk = int(scan.get("device", {}).get("sdk") or 0)
    google_play = "com.android.vending" in installed

    remove = Section("remove", "Remove apps",
                     "Tick what should be removed. Nothing changes until you press Apply.")
    restrict = Section("restrict", "Restrict apps",
                       "These stay installed and open normally; they just cannot run in the background.")
    settings = Section("settings", "Settings", "A few safe system settings.")
    manual = Section("manual", "Do these yourself",
                     "These need a tap on the phone and cannot be changed over ADB.")

    counters = {"A": 0, "F": 0, "R": 0, "D": 0, "E": 0, "P": 0, "Y": 0, "B": 0, "S": 0, "O": 0, "N": 0}
    warnings: list[str] = []
    done: list[str] = []
    candidates: list[dict] = []
    candidate_pkgs: set[str] = set()
    skipped_dependency: list[str] = []

    def next_id(prefix: str) -> str:
        counters[prefix] += 1
        return f"{prefix}{counters[prefix]}"

    def make_item(package: str, action: str, group: str, level: int, risk: str,
                  prefix: str, name: str | None = None, summary: str | None = None,
                  lose: str | None = None, affects: str | None = None,
                  meta: dict | None = None, refuse: bool = False) -> dict:
        info = packages.get(package, {})
        curated = CURATED.get(package, {})
        description = _clean_description((meta or {}).get("description", ""))
        item_name = name or curated.get("name") or _name_for(package, meta)
        item_summary = summary or curated.get("summary") or first_sentence(description, 120) or "Preinstalled package."
        is_downloaded = package in downloaded
        if lose is None:
            lose = curated.get("lose")
        if lose is None:
            if action in {"mute"}:
                lose = "Notifications and background activity. The app stays installed and still opens."
            elif action in {"restrict"}:
                lose = "Background activity only. The app stays installed and opens normally."
            elif is_downloaded:
                lose = "The app and its local data. This copy is deleted completely; reinstall it from the Play Store if needed."
            else:
                lose = "The app. Its updates, data and cache are removed; the system copy stays on the phone and can be restored."
        if affects is None:
            affects = curated.get("affects", "")
            if not affects and meta:
                needed = [p for p in meta.get("neededBy", []) if p in installed and p != package]
                deps = [p for p in meta.get("dependencies", []) if p in installed and p != package]
                parts = []
                if needed:
                    parts.append("Needed by: " + ", ".join(needed[:4]))
                if deps:
                    parts.append("Needs: " + ", ".join(deps[:4]))
                affects = ". ".join(parts)
            if is_downloaded and action == "uninstall":
                affects = (affects + ". " if affects else "") + "The undo file cannot restore a downloaded-type app."
        if not affects:
            affects = "No other effect was found."
        kind = "remove" if group not in {"Rarely used apps"} else "restrict"
        # su may be offered as an opt-in way to *disable* a preinstalled app that the
        # phone refuses to disable normally. Never for downloaded apps, mute-only
        # stores or restrict items, and never for uninstalling.
        su_eligible = (kind == "remove" and not is_downloaded
                       and action in {"uninstall", "disable"} and sdk >= 23)
        item = {
            "id": next_id(prefix),
            "kind": kind,
            "pkg": package,
            "name": item_name,
            "summary": item_summary,
            "does": description or item_summary,
            "lose": lose,
            "affects": affects,
            "risk": risk,
            "level": level,
            "action": action,
            "group": group,
            "downloaded": is_downloaded,
            "su_eligible": su_eligible,
            "refuse": refuse,
            "uad": (meta or {}).get("removal", ""),
            "uad_list": (meta or {}).get("list", ""),
        }
        return item

    # Classify every installed package.
    for package in sorted(installed):
        info = packages[package]
        meta = uad.get(package)
        if package in already_off:
            continue
        reason = protected_reason(package, protected)
        feed = _feed_match(package)
        store = STORES.get(package)
        # Explicit feed/store rules take precedence over generic lockscreen guards.
        if reason and not feed and not store:
            done.append(f"{_name_for(package, meta)} (protected: {reason})")
            continue
        if meta and meta.get("removal") == "Unsafe" and not feed:
            done.append(f"{_name_for(package, meta)} (UAD-ng: Unsafe, never offered)")
            continue
        is_meta = package.startswith(META_PREFIXES)
        if not meta and not feed and not store and not is_meta and package not in PARTNER_EXACT \
                and not _extra_remove_name(package):
            # Unknown package: never guess.
            continue

        if feed:
            action = "uninstall" if sdk >= 26 or package in downloaded else ("hide" if sdk <= 22 else "disable")
            item = make_item(package, action, "Lock-screen stories and ads", 1, "safe", "A",
                             name=(CURATED.get(package, {}).get("name") or FEED_EXACT.get(package) or _name_for(package, meta)),
                             summary="Lock-screen stories, magazine or sponsored content.",
                             meta=meta, refuse=sdk >= 37 or "glance" in package.lower())
            remove.add("Lock-screen stories and ads", item)
            candidates.append(item)
            candidate_pkgs.add(package)
            continue
        if store:
            action = store["mode"]
            store_lose = None
            store_why = store.get("why", "Google Play stays installed.")
            if package == GALAXY_STORE:
                # Mute while Samsung Pay is installed; disable once it is not.
                if installed & SAMSUNG_PAY_PACKAGES:
                    action = "mute"
                else:
                    action = "disable"
                    store_lose = ("The store is switched off: it will not open, update apps or send notifications. "
                                  "Google Play keeps working.")
                    store_why = ("Samsung Pay is not installed, so Galaxy Store is disabled for your user (not uninstalled). "
                                 "Re-enable it from the undo file if you need it. If Samsung refuses, it is muted instead.")
            item = make_item(package, action, "App stores", 1, "safe", "A",
                             name=store.get("name"),
                             summary="A second app store. " + ("Mute it instead of removing it." if action == "mute" else "Disable it instead of removing it." if action == "disable" else "Google Play stays."),
                             lose=store_lose,
                             affects=store_why,
                             meta=meta, refuse=action in {"mute", "disable"})
            remove.add("App stores", item)
            candidates.append(item)
            candidate_pkgs.add(package)
            continue
        extra_name = _extra_remove_name(package)
        if extra_name:
            item = make_item(package, "uninstall", "Your removal list", 1, "safe", "A",
                             name=extra_name,
                             summary="On your removal list. Removed for your user.",
                             meta=meta, refuse=False)
            remove.add("Your removal list", item)
            candidates.append(item)
            candidate_pkgs.add(package)
            continue
        if not is_meta and _is_everyday(package, meta, package in downloaded):
            item = make_item(package, "uninstall", "Apps you may use", 0, "use", "Y",
                             meta=meta, refuse=True)
            remove.add("Apps you may use", item)
            candidates.append(item)
            candidate_pkgs.add(package)
            continue
        if is_meta:
            # Preloaded copies are pre-selected. An app the owner installed from the
            # Play Store is never pre-ticked (it may be one they use).
            mine = package in downloaded
            item = make_item(
                package, "uninstall", "Facebook and Meta", 0 if mine else 1,
                "use" if mine else "safe", "F" if mine else "A",
                summary="Facebook or Meta app. It is removed (disabled if the phone refuses removal).",
                affects=("You installed this one yourself, so it is not pre-selected." if mine else None),
                meta=meta, refuse=True)
            remove.add("Facebook and Meta", item)
            candidates.append(item)
            candidate_pkgs.add(package)
            continue
        if package in PARTNER_EXACT or package.startswith(PARTNER_PREFIXES) or (
            meta and _is_partner(package, meta)
        ):
            item = make_item(package, "uninstall", "Partner preloads", 0, "data", "P",
                             meta=meta, refuse=True)
            remove.add("Partner preloads", item)
            candidates.append(item)
            candidate_pkgs.add(package)
            continue
        if meta and meta.get("removal") == "Expert":
            item = make_item(package, "disable", "Expert (disable only)", 0, "use", "E",
                             meta=meta, refuse=True)
            item["summary"] = "Can break features. It is only disabled, never uninstalled."
            remove.add("Expert (disable only)", item)
            candidates.append(item)
            candidate_pkgs.add(package)
            continue
        if package in downloaded:
            # An app that was installed as a download rather than baked into
            # the system. It might be the owner's own app, so never pre-tick it.
            item = make_item(package, "uninstall", "Apps you may use", 0, "data", "Y",
                             meta=meta, refuse=True)
            remove.add("Apps you may use", item)
            candidates.append(item)
            candidate_pkgs.add(package)
            continue
        if meta and meta.get("removal") == "Advanced":
            group = "Test tools and logs" if TESTLOG_DESC.search(meta.get("description", "")) else "Advanced"
            level = 2 if group == "Test tools and logs" else 0
            item = make_item(package, "uninstall", group, level, "use", "R" if level else "D", meta=meta)
            remove.add(group, item)
            candidates.append(item)
            candidate_pkgs.add(package)
            continue
        if meta and meta.get("removal") == "Recommended":
            group = "Test tools and logs" if TESTLOG_DESC.search(meta.get("description", "")) else "Recommended"
            item = make_item(package, "uninstall", group, 2, "safe", "R", meta=meta)
            remove.add(group, item)
            candidates.append(item)
            candidate_pkgs.add(package)
            continue
        # Anything left (e.g. UAD "Pending" or missing roadmap) is not offered.
        done.append(f"{_name_for(package, meta)} (no safe rating)")

    # Remove candidates that a package which stays on the phone depends on.
    staying = installed - candidate_pkgs
    for item in list(candidates):
        meta = uad.get(item["pkg"], {})
        needed_by_staying = [p for p in meta.get("neededBy", []) if p in staying]
        if needed_by_staying:
            skipped_dependency.append(f"{item['name']} (needed by {', '.join(needed_by_staying[:3])})")
            candidates.remove(item)
            candidate_pkgs.discard(item["pkg"])
            for group in remove.groups.values():
                if item in group:
                    group.remove(item)

    # Restrict candidates: downloaded apps that are rarely used in the background.
    for package in sorted(downloaded):
        if package in candidate_pkgs or package in already_off:
            continue
        if package in packages and packages[package].get("disabled"):
            continue
        if protected_reason(package, protected):
            continue
        meta = uad.get(package) or {}
        description = meta.get("description", "")
        if not RARE_DESC.search(description):
            continue
        if RARE_EXCLUDE_DESC.search(description):
            continue
        if _is_everyday(package, meta, True):
            continue
        level = 2 if re.search(r"shopping|food|travel|game|short video|streaming", description, re.I) else 0
        item = make_item(package, "restrict", "Rarely used apps", level, "use", "B",
                         meta=meta, summary="Runs in the background for offers and updates.")
        item["affects"] = (item["affects"] + " " if item["affects"] != "No other effect was found." else "") + \
            "Notifications and updates may arrive late."
        restrict.add("Rarely used apps", item)

    # Settings: background scanning, only when currently on.
    before_settings = scan.get("settings", {})
    for key, name, summary, old in (
        ("wifi_scan_always_enabled", "Background Wi-Fi scanning off",
         "Stops apps and Google scanning for Wi-Fi networks while Wi-Fi is off.", before_settings.get("wifi_scan_always_enabled")),
        ("ble_scan_always_enabled", "Background Bluetooth scanning off",
         "Stops background Bluetooth scanning while Bluetooth is off.", before_settings.get("ble_scan_always_enabled")),
    ):
        if old in (None, "", "0"):
            continue
        settings.add("Background scanning", {
            "id": next_id("S"), "kind": "setting", "pkg": key, "name": name,
            "summary": summary, "does": "Changes one Android global setting.",
            "lose": "A small amount of location accuracy when the radio is off.",
            "affects": "Normal Wi-Fi and Bluetooth keep working.",
            "risk": "safe", "level": 2, "action": "setting", "group": "Background scanning",
            "old": old, "new": "0", "downloaded": False, "refuse": False,
        })

    # Animation speed: one item with a slider. Never pre-selected.
    old_scales = {key: before_settings.get(key) for key in ANIMATION_KEYS}
    settings.add("Animation speed", {
        "id": next_id("N"), "kind": "animation", "pkg": "animation_scale", "name": "Animation speed",
        "summary": "Make window, transition and animator animations faster, slower or switch them off.",
        "does": "Changes three Android global settings: window_animation_scale, "
                "transition_animation_scale and animator_duration_scale. 1x is normal, 0.5x is twice as fast, "
                "0 turns animations off.",
        "lose": "Nothing is removed. Very low values can make the phone feel abrupt.",
        "affects": "Only how fast the system animates. Your previous values are saved for undo.",
        "risk": "safe", "level": 0, "action": "animation", "group": "Animation speed",
        "old": old_scales, "current": current_animation_scale(old_scales),
        "min": ANIMATION_MIN, "max": ANIMATION_MAX, "step": ANIMATION_STEP, "suggested": 0.5,
        "downloaded": False, "refuse": False,
    })

    # Manual tips
    brand = scan.get("device", {}).get("skin_key", "generic")
    tips = list(BRAND_TIPS.get(brand, BRAND_TIPS["generic"]))
    tips.append(("Lock-screen stories", GLANCE_PATHS.get(brand, GLANCE_PATHS["generic"]),
                 "Use this if the feed is built into the lock screen instead of a removable app."))
    manual_items = []
    for index, tip in enumerate(tips + GENERIC_MANUAL, start=1):
        title, path = tip[0], tip[1]
        why = tip[2] if len(tip) > 2 else ""
        manual_items.append({"id": f"M{index}", "name": title, "path": path, "why": why,
                             "kind": "manual", "risk": "safe", "level": 0})
    manual.groups["Manual"] = manual_items

    # Warnings
    if not uad:
        warnings.append("The UAD-ng list could not be loaded. Only built-in rules are shown. Connect to the internet and refresh the list for full coverage.")
    if not google_play:
        warnings.append("Google Play is not installed. Stores that are the phone's only app source are muted, not removed.")
    if sdk >= 37:
        warnings.append("Android 17+ may refuse to uninstall preinstalled apps. The tool then disables them or restricts their background activity, based on your choice.")
    if sdk and sdk < 26:
        warnings.append("Android 8 or older has no restore command for preinstalled apps. Those apps are disabled (Android 6–7.1) or hidden (Android 5) instead of uninstalled.")
    if scan.get("other_users"):
        warnings.append("Extra user profiles were found. This tool only ever touches user 0 (the main user).")
    if scan.get("management", {}).get("managed"):
        warnings.append("This phone looks work/school managed. Debloating is blocked; ask your IT department instead.")
    if skipped_dependency:
        warnings.append("Some apps were not offered because a staying app depends on them: " + "; ".join(skipped_dependency[:6]))

    remove_groups = [g for g in GROUP_ORDER if g in remove.groups]
    sections = [
        remove.as_dict(remove_groups),
        restrict.as_dict(["Rarely used apps"]),
        settings.as_dict(["Animation speed", "Background scanning"]),
        manual.as_dict(["Manual"]),
    ]
    total_candidates = len(candidates)
    return {
        "device": scan.get("device", {}),
        "sections": sections,
        "done": done[:80],
        "done_count": len(done),
        "warnings": warnings,
        "stats": {
            "installed": scan.get("counts", {}).get("installed", len(installed)),
            "system": scan.get("counts", {}).get("system"),
            "downloaded": scan.get("counts", {}).get("downloaded"),
            "disabled": scan.get("counts", {}).get("disabled"),
            "protected": len(protected),
            "candidates": total_candidates,
            "restrict": len(restrict.groups.get("Rarely used apps", [])),
        },
        "uad": uad_meta,
        "settings_before": before_settings,
        "brand": brand,
        "blocked": scan.get("blocked"),
    }


ANIMATION_KEYS = ("window_animation_scale", "transition_animation_scale", "animator_duration_scale")
ANIMATION_MIN, ANIMATION_MAX, ANIMATION_STEP = 0.0, 2.0, 0.05


def current_animation_scale(values: dict) -> float:
    """The scale the phone uses now. An unset value means Android's default of 1."""
    for key in ANIMATION_KEYS:
        try:
            value = float(str(values.get(key)).strip())
        except (TypeError, ValueError):
            continue
        if 0 <= value <= 100:
            return value
    return 1.0


def selection_ids(plan: dict) -> set[str]:
    ids: set[str] = set()
    for section in plan.get("sections", []):
        for group in section.get("groups", []):
            for item in group.get("items", []):
                if item.get("kind") != "manual":
                    ids.add(item["id"])
    return ids


def items_by_id(plan: dict) -> dict[str, dict]:
    result: dict[str, dict] = {}
    for section in plan.get("sections", []):
        for group in section.get("groups", []):
            for item in group.get("items", []):
                result[item["id"]] = item
    return result
