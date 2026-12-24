"""Optional: change the system animation speed (a small, reversible settings change)."""

from __future__ import annotations

from datetime import datetime

from .adb import Adb
from .work import Session

KEYS = ("window_animation_scale", "transition_animation_scale", "animator_duration_scale")
MIN_SCALE, MAX_SCALE = 0.0, 10.0


class AnimationError(ValueError):
    pass


def parse_scale(value) -> float:
    try:
        scale = float(value)
    except (TypeError, ValueError):
        raise AnimationError("The animation scale must be a number.")
    if not MIN_SCALE <= scale <= MAX_SCALE or scale != scale:
        raise AnimationError(f"The animation scale must be between {MIN_SCALE:g} and {MAX_SCALE:g}.")
    return round(scale, 2)


def read_scales(adb: Adb) -> dict[str, str | None]:
    """Current raw values. None means the key is unset, which Android treats as 1.0."""
    values: dict[str, str | None] = {}
    for key in KEYS:
        text = adb.shell("settings", "get", "global", key, timeout=20).stdout.strip()
        values[key] = None if text in {"", "null"} else text
    return values


def _same(read: str | None, wanted: float) -> bool:
    try:
        return abs(float(read) - wanted) < 1e-6
    except (TypeError, ValueError):
        return False


def set_scales(adb: Adb, session: Session, scale) -> dict:
    wanted = parse_scale(scale)
    text = f"{wanted:g}"
    before = read_scales(adb)
    # Undo is written first, and restores each key to exactly what it was (or unsets it).
    for key in KEYS:
        old = before[key]
        undo = [f"settings put global {key} {old}"] if old is not None else [f"settings delete global {key}"]
        session.append_undo({
            "time": datetime.now().astimezone().isoformat(timespec="seconds"),
            "package": key, "name": f"Animation: {key}", "action": "setting",
            "restorable": True, "undo_shell": undo, "note": "",
        })
    failed: list[str] = []
    for key in KEYS:
        result = adb.shell("settings", "put", "global", key, text, timeout=20)
        after = adb.shell("settings", "get", "global", key, timeout=20).stdout.strip()
        if _same(after, wanted):
            session.append_log(key, "setting", "Success", f"{before[key]} -> {after}")
        else:
            failed.append(key)
            session.append_log(key, "setting", "Failed", (result.output or f"read back {after!r}")[:200])
    values = read_scales(adb)
    if failed:
        raise AnimationError("The phone did not accept the change for: " + ", ".join(failed))
    return {"scale": wanted, "values": values, "previous": before}
