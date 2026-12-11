"""Small cross-platform helpers shared by the backend."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path


def is_windows() -> bool:
    return os.name == "nt"


def app_data_dir() -> Path:
    """Return a writable per-user directory for cache and sessions."""
    override = os.environ.get("DEBLOATER_HOME")
    if override:
        path = Path(override).expanduser()
    elif is_windows():
        base = os.environ.get("LOCALAPPDATA") or os.environ.get("APPDATA")
        path = Path(base) / "Debloater" if base else Path.home() / ".debloater"
    else:
        path = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local/share")) / "debloater"
    path.mkdir(parents=True, exist_ok=True)
    return path


def resource_dir() -> Path:
    """Directory that contains bundled static files (works in PyInstaller)."""
    bundle = getattr(sys, "_MEIPASS", None)
    if bundle:
        return Path(bundle)
    return Path(__file__).resolve().parent.parent


def hidden_process_kwargs() -> dict:
    """Avoid a console window for child processes on Windows."""
    if not is_windows():
        return {}
    startupinfo = subprocess.STARTUPINFO()
    startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    return {
        "startupinfo": startupinfo,
        "creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0),
    }


def which_adb() -> list[str]:
    """Candidate adb locations, most likely first. Never raises."""
    candidates: list[str] = []
    explicit = os.environ.get("DEBLOATER_ADB")
    if explicit:
        candidates.append(explicit)
    found = shutil.which("adb")
    if found:
        candidates.append(found)
    if is_windows():
        local = os.environ.get("LOCALAPPDATA", "")
        home = Path.home()
        candidates += [
            r"C:\platform-tools\adb.exe",
            r"C:\adb\adb.exe",
            str(Path(local) / "Android" / "Sdk" / "platform-tools" / "adb.exe"),
            str(Path(local) / "Microsoft" / "WinGet" / "Links" / "adb.exe"),
            str(home / "Downloads" / "platform-tools" / "adb.exe"),
            str(home / "Desktop" / "platform-tools" / "adb.exe"),
        ]
    else:
        home = Path.home()
        candidates += [
            str(home / "platform-tools" / "adb"),
            str(home / "Downloads" / "platform-tools" / "adb"),
            str(home / "Library" / "Android" / "sdk" / "platform-tools" / "adb"),
            "/usr/local/bin/adb",
            "/opt/homebrew/bin/adb",
        ]
    unique: list[str] = []
    for item in candidates:
        if item and item not in unique:
            unique.append(item)
    return unique


def resolve_adb(explicit: str | None = None) -> str | None:
    """Resolve an adb executable. An explicit path must exist."""
    if explicit:
        expanded = os.path.expanduser(explicit.strip().strip('"'))
        if Path(expanded).is_file():
            return expanded
        found = shutil.which(expanded)
        return found
    for candidate in which_adb():
        if Path(candidate).is_file():
            return candidate
    return None


def write_text(path: Path, text: str, *, newline: str = "\n", bom: bool = False) -> None:
    """Write UTF-8 text atomically without a BOM unless requested."""
    path.parent.mkdir(parents=True, exist_ok=True)
    data = text.replace("\r\n", "\n").replace("\n", newline)
    raw = data.encode("utf-8")
    if bom:
        raw = b"\xef\xbb\xbf" + raw
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_bytes(raw)
    os.replace(tmp, path)


def human_mb(value: float | None) -> str:
    if value is None:
        return "not measured"
    if abs(value) >= 1024:
        return f"{value / 1024:.2f} GB"
    return f"{value:.1f} MB"
