"""Install Google's platform-tools into the app's data folder, after consent."""
import os
import subprocess
import sys
import tempfile
import time
import urllib.request
import zipfile
from pathlib import Path

from .utils import app_data_dir

BASE = "https://dl.google.com/android/repository/platform-tools-latest-{}.zip"
MAX_BYTES = 100 * 1024 * 1024


def os_name(platform=sys.platform):
    return "windows" if platform.startswith("win") else "darwin" if platform == "darwin" else "linux"


def installed_path(root=None):
    """The app's own copy of adb, or None."""
    exe = "adb.exe" if os_name() == "windows" else "adb"
    path = Path(root or app_data_dir()) / "platform-tools" / exe
    return path if path.is_file() else None


def stop_server(adb):
    """A running adb server keeps adb.exe locked on Windows."""
    try:
        subprocess.run([str(adb), "kill-server"], capture_output=True, timeout=15)
        time.sleep(1)
    except (OSError, subprocess.SubprocessError):
        pass


def _swap(new, target, old):
    """Put the new folder in place, restoring the previous one on failure."""
    had_old = target.exists()
    if had_old:
        target.rename(old)
    try:
        new.rename(target)
    except OSError:
        if had_old:
            old.rename(target)
        raise


def install(opener=urllib.request.urlopen, root=None, replace=False, running=None):
    """Return the path to adb, downloading it if missing or if replace is set."""
    root = Path(root or app_data_dir())
    exe = "adb.exe" if os_name() == "windows" else "adb"
    target = root / "platform-tools"
    if (target / exe).is_file() and not replace:
        return target / exe
    root.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=root) as temp:
        archive = Path(temp) / "tools.zip"
        size = 0
        with opener(BASE.format(os_name()), timeout=60) as response, open(archive, "wb") as out:
            while chunk := response.read(1 << 16):
                size += len(chunk)
                if size > MAX_BYTES:
                    raise ValueError("The download is larger than expected.")
                out.write(chunk)
        with zipfile.ZipFile(archive) as bundle:
            for item in bundle.infolist():
                parts = item.filename.replace("\\", "/").split("/")
                if parts[0] != "platform-tools" or ".." in parts:
                    raise ValueError("The download has unexpected contents.")
                path = bundle.extract(item, temp)
                if (item.external_attr >> 16) & 0o111 and not item.is_dir():
                    os.chmod(path, 0o755)
        unpacked = Path(temp) / "platform-tools"
        if not (unpacked / exe).is_file():
            raise ValueError("adb was not found in the download.")
        if running:
            stop_server(running)  # only after the download has checked out
        _swap(unpacked, target, Path(temp) / "previous")
    return target / exe
