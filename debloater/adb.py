"""ADB discovery and command execution with careful, list-based arguments."""

from __future__ import annotations

import os
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path

from .utils import hidden_process_kwargs, resolve_adb


class AdbError(RuntimeError):
    pass


@dataclass
class Result:
    args: list[str]
    returncode: int
    stdout: str
    stderr: str
    timed_out: bool = False

    @property
    def ok(self) -> bool:
        return self.returncode == 0 and not self.timed_out

    @property
    def output(self) -> str:
        """stdout and stderr combined, the way a terminal sees it."""
        if self.stderr:
            return (self.stdout + "\n" + self.stderr).strip()
        return self.stdout.strip()


def parse_devices(text: str) -> list[dict]:
    devices: list[dict] = []
    for line in text.splitlines():
        line = line.rstrip()
        if not line or line.startswith("List of devices") or line.startswith("adb server"):
            continue
        parts = line.split()
        if len(parts) < 2:
            continue
        serial, state = parts[0], parts[1]
        extra: dict[str, str] = {}
        for token in parts[2:]:
            if ":" in token:
                key, _, value = token.partition(":")
                extra[key] = value
        devices.append(
            {
                "serial": serial,
                "state": state,
                "product": extra.get("product", ""),
                "model": extra.get("model", "").replace("_", " "),
                "device": extra.get("device", ""),
                "transport_id": extra.get("transport_id", ""),
            }
        )
    return devices


class Adb:
    def __init__(self, executable: str, serial: str | None = None):
        self.executable = executable
        self.serial = serial
        self._version: str | None = None

    @classmethod
    def discover(cls, explicit: str | None = None) -> "Adb | None":
        path = resolve_adb(explicit)
        return cls(path) if path else None

    def with_serial(self, serial: str | None) -> "Adb":
        return Adb(self.executable, serial)

    def _prefix(self) -> list[str]:
        args = [self.executable]
        if self.serial:
            args += ["-s", self.serial]
        return args

    def run(
        self,
        args: list[str],
        *,
        timeout: float = 60,
        input_text: str | None = None,
    ) -> Result:
        command = self._prefix() + args
        try:
            completed = subprocess.run(
                command,
                input=input_text,
                capture_output=True,
                text=True,
                errors="replace",
                timeout=timeout,
                **hidden_process_kwargs(),
            )
            return Result(args, completed.returncode, completed.stdout or "", completed.stderr or "")
        except subprocess.TimeoutExpired as exc:
            stdout = exc.stdout.decode("utf-8", "replace") if isinstance(exc.stdout, bytes) else (exc.stdout or "")
            stderr = exc.stderr.decode("utf-8", "replace") if isinstance(exc.stderr, bytes) else (exc.stderr or "")
            return Result(args, -1, stdout, stderr, timed_out=True)
        except FileNotFoundError as exc:
            raise AdbError(f"adb was not found at {self.executable}") from exc
        except OSError as exc:
            raise AdbError(f"Could not run adb: {exc}") from exc

    def shell(self, *args: str, timeout: float = 60) -> Result:
        return self.run(["shell", *args], timeout=timeout)

    def version(self) -> str:
        if self._version is None:
            result = self.run(["version"], timeout=15)
            if not result.ok:
                raise AdbError(result.output or "adb version failed")
            first = result.stdout.splitlines()[0] if result.stdout else "adb"
            self._version = first.strip()
        return self._version

    def start_server(self) -> Result:
        return self.run(["start-server"], timeout=30)

    def devices(self) -> list[dict]:
        result = self.run(["devices", "-l"], timeout=30)
        if not result.ok:
            raise AdbError(result.output or "adb devices failed")
        return parse_devices(result.stdout)

    def wait_for_device(self, timeout: float = 180) -> bool:
        result = self.run(["wait-for-device"], timeout=timeout)
        return result.ok

    def getprop(self, name: str) -> str:
        result = self.shell("getprop", name, timeout=20)
        if result.timed_out:
            return ""
        return result.stdout.strip()

    def getprop_all(self) -> dict[str, str]:
        result = self.shell("getprop", timeout=30)
        props: dict[str, str] = {}
        for line in result.stdout.splitlines():
            match = re.match(r"^\[([^\]]+)\]:\s*\[(.*)\]\s*$", line.strip())
            if match:
                props[match.group(1)] = match.group(2)
        return props


def adb_install_hint() -> str:
    return (
        "adb was not found. Install Google's official SDK Platform-Tools from "
        "https://developer.android.com/tools/releases/platform-tools, unzip it, "
        "then use Detect again or choose the full path to adb."
    )


def adb_env_path() -> str:
    return os.environ.get("DEBLOATER_ADB", "")
