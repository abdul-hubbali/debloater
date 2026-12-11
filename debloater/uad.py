"""Download and cache the UAD-ng package list."""

from __future__ import annotations

import json
import os
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

from .utils import write_text

UAD_URL = (
    "https://raw.githubusercontent.com/Universal-Debloater-Alliance/"
    "universal-android-debloater-next-generation/main/resources/assets/uad_lists.json"
)
CACHE_MAX_AGE = 7 * 24 * 3600


def _meta(source: str, data: dict | None, error: str = "") -> dict:
    return {
        "source": source,
        "count": len(data or {}),
        "error": error,
        "url": UAD_URL,
    }


def load_uad(cache_dir: Path, *, refresh: bool = False, job=None, timeout: float = 45) -> tuple[dict, dict]:
    """Return (list, metadata). Falls back to a cached copy when offline."""
    cache_dir.mkdir(parents=True, exist_ok=True)
    path = cache_dir / "uad_lists.json"
    cached: dict | None = None
    if path.exists():
        try:
            cached = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(cached, dict):
                cached = None
        except (OSError, ValueError):
            cached = None
    if cached and not refresh:
        age = datetime.now().timestamp() - path.stat().st_mtime
        if age < CACHE_MAX_AGE:
            meta = _meta("cache", cached)
            meta["updated"] = datetime.fromtimestamp(path.stat().st_mtime, timezone.utc).astimezone().isoformat(timespec="seconds")
            if job:
                job.log(f"Using the cached UAD-ng list ({len(cached):,} packages)", 74)
            return cached, meta
    if job:
        job.log("Downloading the UAD-ng package list", 72)
    try:
        request = urllib.request.Request(UAD_URL, headers={"User-Agent": "Debloater/1.0 (+local ADB tool)"})
        with urllib.request.urlopen(request, timeout=timeout) as response:
            raw = response.read()
        data = json.loads(raw.decode("utf-8"))
        if not isinstance(data, dict) or len(data) < 1000:
            raise ValueError("The downloaded list does not look like UAD-ng")
        write_text(path, json.dumps(data, separators=(",", ":")))
        meta = _meta("download", data)
        meta["updated"] = datetime.now().astimezone().isoformat(timespec="seconds")
        if job:
            job.log(f"UAD-ng list loaded ({len(data):,} packages)", 76)
        return data, meta
    except Exception as exc:  # offline, DNS failure, bad JSON
        error = str(exc)
        if cached:
            meta = _meta("stale-cache", cached, error)
            meta["updated"] = datetime.fromtimestamp(path.stat().st_mtime, timezone.utc).astimezone().isoformat(timespec="seconds")
            if job:
                job.log(f"Could not refresh UAD-ng ({error}). Using the cached list.", 76)
            return cached, meta
        if job:
            job.log(f"UAD-ng could not be loaded ({error}). Built-in rules only.", 76)
        return {}, _meta("none", {}, error)


def clear_cache(cache_dir: Path) -> None:
    try:
        os.remove(cache_dir / "uad_lists.json")
    except OSError:
        pass
