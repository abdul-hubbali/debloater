"""Check GitHub Releases for a newer version. Runs only when the user asks."""
import json
import re
import shutil
import sys
import tempfile
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

from . import APP_NAME, __version__

REPO = "abdul-hubbali/debloater"
API_URL = f"https://api.github.com/repos/{REPO}/releases/latest"
RELEASES_URL = f"https://github.com/{REPO}/releases"


def _parts(version):
    match = re.fullmatch(r"[vV]?(\d+)\.(\d+)\.(\d+)", str(version).strip())
    return tuple(map(int, match.groups())) if match else None


def check_update(opener=urllib.request.urlopen, current=__version__):
    result = {"current": current, "update": False, "url": RELEASES_URL}
    request = urllib.request.Request(
        API_URL, headers={"User-Agent": APP_NAME, "Accept": "application/vnd.github+json"})
    try:
        with opener(request, timeout=10) as response:
            tag = json.load(response)["tag_name"]
    except urllib.error.HTTPError as error:
        result["message"] = ("No releases have been published yet." if error.code == 404
                             else "GitHub refused the request. Try again later.")
        return result
    except (OSError, ValueError, KeyError, TypeError):
        result["message"] = "Could not check for updates. Check your internet connection."
        return result
    latest = _parts(tag)
    if latest is None:
        result["message"] = "The latest release has an unrecognised version number."
    elif latest > _parts(current):
        result.update(latest=tag, update=True, message=f"Version {tag.lstrip('vV')} is available. You have {current}.")
    else:
        result["message"] = f"You are up to date (version {current})."
    return result


ARCHIVE_URL = f"https://github.com/{REPO}/archive/refs/tags/{{}}.zip"
MAX_BYTES = 50 * 1024 * 1024
APP_ROOT = Path(__file__).resolve().parent.parent


def manual_reason(root=APP_ROOT):
    """Why this copy cannot update itself, or None if it can."""
    if getattr(sys, "frozen", False):
        return "This is a packaged build, so download the new version yourself."
    if (Path(root) / ".git").exists():
        return "This is a Git copy, so update it with git pull."
    return None


def _unpack(archive, folder, version):
    """Extract the release and check that it is the version we expect."""
    with zipfile.ZipFile(archive) as bundle:
        for name in bundle.namelist():
            if ".." in name.split("/") or name.startswith(("/", "\\")) or ":" in name:
                raise ValueError("The download has unsafe file names.")
        bundle.extractall(folder)
    tops = [p for p in Path(folder).iterdir() if p.is_dir()]
    if len(tops) != 1:
        raise ValueError("The download has unexpected contents.")
    new = tops[0]
    init = new / "debloater" / "__init__.py"
    if not init.is_file() or not (new / "web" / "index.html").is_file():
        raise ValueError("The download is not a Debloater release.")
    if f'__version__ = "{version}"' not in init.read_text(encoding="utf-8"):
        raise ValueError("The release does not contain the version its tag names.")
    for source in new.rglob("*.py"):
        compile(source.read_bytes(), source.name, "exec")
    return new


def _replace_files(new, root, backup):
    """Copy changed files over the app, restoring the old ones if anything fails."""
    done = []
    try:
        for source in sorted(p for p in new.rglob("*") if p.is_file()):
            relative = source.relative_to(new)
            target = root / relative
            if target.is_file() and target.read_bytes() == source.read_bytes():
                continue
            saved = None
            if target.is_file():
                saved = backup / relative
                saved.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(target, saved)
            done.append((target, saved))
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, target)
            if target.suffix == ".sh":
                target.chmod(target.stat().st_mode | 0o755)
    except OSError:
        for target, saved in reversed(done):
            if saved:
                shutil.copyfile(saved, target)
            else:
                target.unlink(missing_ok=True)
        raise


def apply_update(opener=urllib.request.urlopen, root=APP_ROOT, current=__version__):
    """Download the latest release over this copy. Returns the new version."""
    root = Path(root)
    reason = manual_reason(root)
    if reason:
        raise ValueError(reason)
    found = check_update(opener, current)
    if not found["update"]:
        raise ValueError(found["message"])
    version = found["latest"].lstrip("vV")
    with tempfile.TemporaryDirectory() as temp:
        archive = Path(temp) / "release.zip"
        size = 0
        with opener(ARCHIVE_URL.format(found["latest"]), timeout=60) as response, open(archive, "wb") as out:
            while chunk := response.read(1 << 16):
                size += len(chunk)
                if size > MAX_BYTES:
                    raise ValueError("The download is larger than expected.")
                out.write(chunk)
        new = _unpack(archive, Path(temp) / "new", version)
        _replace_files(new, root, Path(temp) / "backup")
    return version
