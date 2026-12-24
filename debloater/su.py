"""Optional root (su) fallback for disabling preinstalled apps.

Rules this module enforces:

* su is only ever used to **disable** a package (``pm disable-user``) and to
  re-enable it again on undo (``pm enable``). There is deliberately no helper
  for uninstalling, hiding or anything else, so no caller can use su for that.
* su is only used for apps the user explicitly ticked for it.
* The probe and the commands run lazily, so a phone without root is never
  touched and never asked for a root grant unless the normal disable failed.
"""

from __future__ import annotations

import re

from .adb import Adb, Result

PACKAGE_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_]*(\.[A-Za-z0-9_]+)+$")

# Two common su calling conventions. Magisk, KernelSU and modern SuperSU use
# "su -c '<command>'"; some older su binaries want "su 0 <command>".
_STYLES = ("dash_c", "uid")


def _wrap(style: str, command: str) -> str:
    if style == "dash_c":
        return f"su -c '{command}'"
    return f"su 0 {command}"


class SuAccess:
    """Per-run su state: which apps may use it, and whether su works at all."""

    def __init__(self, adb: Adb, allowed_ids: set[str] | None = None):
        self.adb = adb
        self.allowed_ids = set(allowed_ids or ())
        self._checked = False
        self._ok = False
        self._style = _STYLES[0]
        self._detail = ""
        self.disabled: set[str] = set()

    # -- who may use su --------------------------------------------------------
    def wants(self, item: dict) -> bool:
        """True only for an item the user ticked for su and that is eligible."""
        return bool(item.get("id") in self.allowed_ids and item.get("su_eligible"))

    # -- availability ------------------------------------------------------------
    def available(self) -> tuple[bool, str]:
        """Check once whether the phone grants root to adb shell.

        Some root managers show a grant prompt on the phone, so the timeout is
        generous.
        """
        if self._checked:
            return self._ok, self._detail
        self._checked = True
        notes: list[str] = []
        for style in _STYLES:
            result = self.adb.shell(_wrap(style, "id"), timeout=60)
            text = (result.output or "").strip()
            if "uid=0" in text:
                self._ok, self._style, self._detail = True, style, ""
                return True, ""
            notes.append(text[:120] or "no output")
        self._detail = "su is not available or was not granted (" + "; ".join(notes) + ")"
        return False, self._detail

    # -- the only two commands su may run -----------------------------------------
    def disable(self, package: str) -> Result:
        if not PACKAGE_RE.match(package or ""):
            raise ValueError(f"Not a valid package name: {package!r}")
        return self.adb.shell(_wrap(self._style, f"pm disable-user --user 0 {package}"), timeout=60)

    def enable_command(self, package: str) -> str:
        """The undo command (a single shell string) that re-enables a su-disabled app."""
        if not PACKAGE_RE.match(package or ""):
            raise ValueError(f"Not a valid package name: {package!r}")
        return _wrap(self._style, f"pm enable --user 0 {package}")
