"""Check GitHub Releases for a newer version. Runs only when the user asks."""
import json
import re
import urllib.error
import urllib.request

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
        result.update(update=True, message=f"Version {tag.lstrip('vV')} is available. You have {current}.")
    else:
        result["message"] = f"You are up to date (version {current})."
    return result
