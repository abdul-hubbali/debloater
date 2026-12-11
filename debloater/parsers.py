"""Parsers for the ADB output used by the app.

All parsers are deliberately tolerant: Android vendors change wording and
units between releases. When a value cannot be measured, return None instead
of inventing one.
"""

from __future__ import annotations

import re
from typing import Iterable


def parse_package_list(text: str) -> dict[str, str]:
    """Return {package: apk_path}. Handles --user 0 -f output."""
    packages: dict[str, str] = {}
    for raw in text.splitlines():
        line = raw.strip()
        if not line.startswith("package:"):
            continue
        body = line[len("package:") :].strip()
        if "=" in body:
            path, _, package = body.rpartition("=")
        else:
            path, package = "", body
        package = package.strip()
        if package:
            packages[package] = path.strip()
    return packages


def package_names(text: str) -> list[str]:
    return list(parse_package_list(text))


def _to_mb(value: str, default_unit: str = "K") -> float | None:
    value = value.strip().replace(",", "")
    if not value or value == "-":
        return None
    match = re.match(r"^([0-9]+(?:\.[0-9]+)?)\s*([KMGTP]?)i?B?$", value, re.I)
    if not match:
        return None
    number = float(match.group(1))
    unit = (match.group(2) or default_unit).upper()
    factor = {"K": 1 / 1024, "M": 1, "G": 1024, "T": 1024 * 1024, "P": 1024**3}.get(unit, 1 / 1024)
    return number * factor


def parse_df(text: str) -> dict:
    """Parse `df /data` into MB values.

    Supports toybox (1K-blocks), older Android (Size Used Free with G/M
    suffixes) and busybox layouts.
    """
    lines = [line for line in text.splitlines() if line.strip()]
    if not lines:
        return {"used_mb": None, "free_mb": None, "total_mb": None}
    header = lines[0].lower()
    if "1k-blocks" in header or "1024-blocks" in header:
        default_unit = "K"
    elif "size" in header and "used" in header and "free" in header:
        default_unit = "B" if "bytes" in header else "K"
    else:
        default_unit = "K"
    row = None
    for line in lines[1:]:
        if "/data" in line.split():
            row = line.split()
    if row is None:
        return {"used_mb": None, "free_mb": None, "total_mb": None}
    # Typical: Filesystem 1K-blocks Used Available Use% Mounted on
    if len(row) >= 6 and row[-1] == "/data":
        used = _to_mb(row[-4], default_unit)
        free = _to_mb(row[-3], default_unit)
        total = _to_mb(row[-5], default_unit)
        if total is not None and total < max(used or 0, free or 0):
            total = None
        return {"used_mb": used, "free_mb": free, "total_mb": total}
    # Fallback: Size Used Free ... /data
    if len(row) >= 4 and row[-1] == "/data":
        total = _to_mb(row[-4], default_unit)
        used = _to_mb(row[-3], default_unit)
        free = _to_mb(row[-2], default_unit)
        return {"used_mb": used, "free_mb": free, "total_mb": total}
    return {"used_mb": None, "free_mb": None, "total_mb": None}


_MEM_RE = re.compile(r"([0-9][0-9,\.]*)\s*([KMG])?B?", re.I)


def _mem_mb(text: str, key: str) -> float | None:
    match = re.search(rf"^{re.escape(key)}\s*:\s*([0-9][0-9,\.]*)\s*([KMG])?B?", text, re.M | re.I)
    if not match:
        return None
    number = float(match.group(1).replace(",", ""))
    unit = (match.group(2) or "K").upper()
    factor = {"K": 1 / 1024, "M": 1, "G": 1024}.get(unit, 1 / 1024)
    return number * factor


def parse_meminfo(text: str) -> dict:
    """Return whole-phone RAM and per-process PSS in MB."""
    processes: dict[str, float] = {}
    in_processes = False
    for line in text.splitlines():
        lowered = line.lower().strip()
        if lowered.startswith("total pss by process"):
            in_processes = True
            continue
        if in_processes:
            if not line.strip():
                if processes:
                    break
                continue
            match = re.match(r"^\s*([0-9][0-9,\.]*)\s*[kK]B?\s*:\s*(\S+)", line)
            if not match:
                if line.strip().endswith(":") and not processes:
                    continue
                if not line.startswith(" "):
                    break
                continue
            value = float(match.group(1).replace(",", "")) / 1024
            process = match.group(2).split(":")[0].strip()
            processes[process] = processes.get(process, 0) + value
    return {
        "total_mb": _mem_mb(text, "Total RAM"),
        "used_mb": _mem_mb(text, "Used RAM"),
        "free_mb": _mem_mb(text, "Free RAM"),
        "pss_mb": processes,
    }


def parse_uptime(text: str) -> float | None:
    match = re.search(r"([0-9]+(?:\.[0-9]+)?)", text)
    return float(match.group(1)) if match else None


def parse_diskstats(text: str) -> dict[str, dict[str, float]]:
    """Return per-package sizes in MB when the phone reports them."""

    def array(label: str) -> list[str] | None:
        match = re.search(rf"{re.escape(label)}\s*:\s*\[(.*?)\]", text, re.S | re.I)
        if not match:
            return None
        return [item.strip().strip("\"'") for item in match.group(1).replace("\n", " ").split(",")]

    packages = array("Package Names")
    if not packages:
        return {}
    sizes = array("App Sizes") or []
    data = array("App Data Sizes") or []
    cache = array("Cache Sizes") or []
    result: dict[str, dict[str, float]] = {}
    for index, package in enumerate(packages):
        package = package.strip()
        if not package:
            continue
        values: dict[str, float] = {}
        for label, source in (("app", sizes), ("data", data), ("cache", cache)):
            if index < len(source):
                try:
                    values[label] = float(source[index].replace(",", "")) / (1024 * 1024)
                except ValueError:
                    values[label] = 0.0
        if values:
            values["total"] = sum(values.values())
            result[package] = values
    return result


def parse_webview(text: str) -> list[str]:
    packages: list[str] = []
    for match in re.finditer(r"Current WebView package[^:]*:\s*(?:\(([^,)]+)|([A-Za-z0-9_.]+))", text, re.I):
        value = (match.group(1) or match.group(2) or "").strip()
        if re.match(r"^[A-Za-z0-9_]+(\.[A-Za-z0-9_]+)+$", value):
            packages.append(value)
    if not packages:
        for match in re.finditer(r"Current WebView package[^\n]*?([A-Za-z][A-Za-z0-9_]*(?:\.[A-Za-z0-9_]+){2,})", text):
            packages.append(match.group(1))
    return list(dict.fromkeys(packages))


def parse_role_holders(text: str) -> list[str]:
    packages: list[str] = []
    for token in re.split(r"[\s,;]+", text):
        token = token.strip().split("/")[0]
        if re.match(r"^[A-Za-z][A-Za-z0-9_]*(?:\.[A-Za-z0-9_]+){1,}$", token):
            if token.lower() in {"no", "none", "role", "holders", "found", "error"}:
                continue
            if token.startswith("android.app.role."):
                continue
            packages.append(token)
    return list(dict.fromkeys(packages))


def parse_component_package(text: str) -> list[str]:
    """Extract package names from resolve-activity / dumpsys component lines."""
    found: list[str] = []
    for match in re.finditer(r"\b([A-Za-z][A-Za-z0-9_]*(?:\.[A-Za-z0-9_]+)+)/(?:[A-Za-z0-9_.$]+)", text):
        found.append(match.group(1))
    if not found:
        for line in text.splitlines():
            candidate = line.strip()
            if re.match(r"^[A-Za-z][A-Za-z0-9_]*(?:\.[A-Za-z0-9_]+){1,}$", candidate):
                found.append(candidate)
    return list(dict.fromkeys(found))


def parse_input_method(text: str) -> list[str]:
    values: list[str] = []
    for token in text.replace("\n", ":").split(":"):
        token = token.strip().split("/")[0]
        if re.match(r"^[A-Za-z][A-Za-z0-9_]*(?:\.[A-Za-z0-9_]+){1,}$", token):
            values.append(token)
    return list(dict.fromkeys(values))


def parse_device_policy(text: str) -> dict:
    owners: list[str] = []
    admins: list[str] = []
    for line in text.splitlines():
        lowered = line.lower()
        if "device owner" in lowered or "profile owner" in lowered:
            if re.search(r"(?:device|profile)\s+owner\s*:\s*(?:componentinfo\{)?\s*([a-z0-9_.]+)/", lowered):
                match = re.search(r"(?:device|profile)\s+owner\s*:\s*(?:componentinfo\{)?\s*([a-z0-9_.]+)/", lowered)
                if match:
                    owners.append(match.group(1))
        if "componentinfo{" in lowered and ("admin" in lowered or "owner" in lowered):
            for pkg in re.findall(r"componentinfo\{([a-z0-9_.]+)/", lowered):
                if "admin" in lowered:
                    admins.append(pkg)
    # Broad fallback for "Device Owner: ComponentInfo{...}" without a slash.
    for match in re.finditer(r"(?:Device|Profile)\s+Owner[^\n]*?ComponentInfo\{([A-Za-z0-9_.]+)", text, re.I):
        owners.append(match.group(1))
    managed = bool(owners)
    return {
        "managed": managed,
        "owners": list(dict.fromkeys(owners)),
        "admins": list(dict.fromkeys(admins)),
    }


def parse_appops_mode(text: str, operation: str) -> str | None:
    for line in text.splitlines():
        if operation in line:
            match = re.search(r"(?:mode=)?([a-z_]+)\s*$", line.strip(), re.I)
            if match:
                return match.group(1).lower()
    match = re.search(r"\b(allow|ignore|deny|default|foreground|ask)\b", text, re.I)
    return match.group(1).lower() if match else None


def parse_battery(text: str) -> dict:
    result: dict[str, object] = {}
    for key in ("level", "temperature", "status", "health"):
        match = re.search(rf"^\s*{key}\s*:\s*(-?[0-9]+)", text, re.M | re.I)
        if match:
            result[key] = int(match.group(1))
    return result


def parse_dexopt_status(text: str) -> dict[str, int]:
    counts: dict[str, int] = {}
    for status in re.findall(r"status=([A-Za-z_-]+)", text):
        counts[status] = counts.get(status, 0) + 1
    return counts


def first_sentence(text: str, limit: int = 180) -> str:
    cleaned = re.sub(r"https?://\S+", "", text or "")
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    if not cleaned:
        return ""
    match = re.match(r"(.+?[.!?])(?:\s|$)", cleaned)
    sentence = match.group(1) if match else cleaned
    if len(sentence) > limit:
        sentence = sentence[: limit - 1].rstrip() + "…"
    return sentence


def uad_name(package: str, description: str) -> str:
    first = next((line.strip() for line in (description or "").splitlines() if line.strip()), "")
    first = re.sub(r"\s*\(https?://\S+\)\s*", "", first).strip(" .:-")
    if not first or len(first) > 64 or first.lower().startswith(("note", "http")):
        first = package.rsplit(".", 1)[-1].replace("_", " ").title()
    return first


def uniq(values: Iterable[str]) -> list[str]:
    return list(dict.fromkeys(values))
