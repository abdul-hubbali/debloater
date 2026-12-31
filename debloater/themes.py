"""Optional themes, downloaded from one GitHub repository. Styling and text only."""
import json
import re
import shutil
import tempfile
import urllib.request
from pathlib import Path

from .utils import app_data_dir

BASE = "https://raw.githubusercontent.com/abdul-hubbali/Theme_Park/main/"
MAX_BYTES = 1024 * 1024
ID = re.compile(r"[a-z][a-z0-9-]{0,30}")
FILES = re.compile(r"theme\.(json|css)|[\w-]+\.(woff2|png|jpg)|[\w-]+\.txt")


def folder(root=None):
    return Path(root or app_data_dir()) / "themes"


def _fetch(opener, path):
    with opener(BASE + path, timeout=20) as response:
        data = response.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise ValueError("A theme file is too large.")
    return data


def _read(directory):
    meta = json.loads((directory / "theme.json").read_text(encoding="utf-8"))
    return {"id": directory.name, "name": str(meta["name"]), "button": str(meta["button"]),
            "disclaimer": [str(p) for p in meta["disclaimer"]]}


def installed(root=None):
    found = []
    for directory in sorted(folder(root).glob("*")):
        if ID.fullmatch(directory.name):
            try:
                found.append(_read(directory))
            except (OSError, ValueError, KeyError, TypeError):
                pass  # a damaged theme is simply not offered
    return found


def catalog(opener=urllib.request.urlopen, root=None):
    have = {t["id"] for t in installed(root)}
    listed = json.loads(_fetch(opener, "index.json"))["themes"]
    return [{"id": t["id"], "name": str(t["name"]), "installed": t["id"] in have}
            for t in listed if ID.fullmatch(t["id"])]


def check_css(text):
    """Themes may not load anything from outside their own folder."""
    lower = text.lower()
    if "@import" in lower or "\\" in text or "image-set" in lower:
        raise ValueError("The theme stylesheet uses something that is not allowed.")
    for target in re.findall(r"url\(\s*['\"]?([^'\")]*)", lower):
        if not (target.startswith("data:") or FILES.fullmatch(target)):
            raise ValueError("The theme stylesheet points outside its folder.")


def install(theme_id, opener=urllib.request.urlopen, root=None):
    listed = json.loads(_fetch(opener, "index.json"))["themes"]
    entry = next((t for t in listed if t["id"] == theme_id), None)
    if not entry or not ID.fullmatch(theme_id):
        raise ValueError("That theme is not in the list.")
    folder(root).mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=folder(root).parent) as temp:
        new = Path(temp) / theme_id
        new.mkdir()
        for name in entry["files"]:
            if not FILES.fullmatch(name):
                raise ValueError("The theme lists a file type that is not allowed.")
            (new / name).write_bytes(_fetch(opener, f"{theme_id}/{name}"))
        check_css((new / "theme.css").read_text(encoding="utf-8"))
        _read(new)
        remove(theme_id, root)
        new.rename(folder(root) / theme_id)


def remove(theme_id, root=None):
    if ID.fullmatch(theme_id):
        shutil.rmtree(folder(root) / theme_id, ignore_errors=True)


def stylesheet(root=None):
    parts = []
    for theme in installed(root):
        try:
            text = (folder(root) / theme["id"] / "theme.css").read_text(encoding="utf-8")
            check_css(text)
        except (OSError, ValueError):
            continue
        parts.append(re.sub(r"url\((['\"]?)(?!data:)", rf"url(\1/themes/{theme['id']}/", text))
    return "\n".join(parts)


def asset(theme_id, name, root=None):
    if ID.fullmatch(theme_id) and FILES.fullmatch(name):
        path = folder(root) / theme_id / name
        if path.is_file():
            return path.read_bytes()
    return None
