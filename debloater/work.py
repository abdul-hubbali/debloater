"""Session files, background jobs and in-memory app state."""

from __future__ import annotations

import csv
import io
import json
import secrets
import threading
import time
import traceback
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from . import __version__
from .utils import app_data_dir, write_text


def now_iso() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def stamp() -> str:
    return datetime.now().strftime("%Y%m%d-%H%M%S")


class Job:
    def __init__(self, kind: str):
        self.id = "job_" + secrets.token_hex(6)
        self.kind = kind
        self.status = "running"  # running | done | error
        self.progress = 0
        self.message = "Starting"
        self.logs: list[str] = []
        self.result: dict | None = None
        self.error: str | None = None
        self.started_at = now_iso()
        self.ended_at: str | None = None

    def log(self, message: str, progress: int | None = None) -> None:
        line = f"{datetime.now().strftime('%H:%M:%S')}  {message}"
        self.logs.append(line)
        if len(self.logs) > 400:
            del self.logs[: len(self.logs) - 400]
        self.message = message
        if progress is not None:
            self.progress = max(0, min(100, int(progress)))

    def finish(self, result: dict | None = None, progress: int = 100) -> None:
        self.status = "done"
        self.result = result
        self.progress = progress
        self.message = "Done"
        self.ended_at = now_iso()
        self.logs.append(f"{datetime.now().strftime('%H:%M:%S')}  Done")

    def fail(self, message: str) -> None:
        self.status = "error"
        self.error = message
        self.message = message
        self.ended_at = now_iso()
        self.logs.append(f"{datetime.now().strftime('%H:%M:%S')}  Error: {message}")

    def as_dict(self) -> dict:
        return {
            "id": self.id,
            "kind": self.kind,
            "status": self.status,
            "progress": self.progress,
            "message": self.message,
            "logs": self.logs[-200:],
            "result": self.result,
            "error": self.error,
            "started_at": self.started_at,
            "ended_at": self.ended_at,
        }


class JobManager:
    def __init__(self):
        self.lock = threading.Lock()
        self.current: Job | None = None

    def start(self, kind: str, target, *args, **kwargs) -> Job:
        with self.lock:
            if self.current and self.current.status == "running":
                raise RuntimeError("Another operation is still running. Wait for it to finish.")
            job = Job(kind)
            self.current = job

        def runner():
            try:
                result = target(job, *args, **kwargs)
                if result is not None:
                    job.finish(result if isinstance(result, dict) else {"result": result})
                elif job.status == "running":
                    job.finish()
            except Exception as exc:  # keep the UI useful instead of dying silently
                job.fail(str(exc) or exc.__class__.__name__)
                job.logs.append(traceback.format_exc(limit=3))

        thread = threading.Thread(target=runner, daemon=True, name=f"debloater-{kind}")
        thread.start()
        return job

    def get(self, job_id: str) -> Job | None:
        with self.lock:
            if self.current and self.current.id == job_id:
                return self.current
        return None


@dataclass
class Session:
    directory: Path
    undo: list[dict] = field(default_factory=list)

    @classmethod
    def create(cls, root: Path | None = None) -> "Session":
        base = root or (app_data_dir() / "sessions")
        path = base / f"{stamp()}-{secrets.token_hex(2)}"
        path.mkdir(parents=True, exist_ok=True)
        return cls(path)

    # -- rollback and log files ------------------------------------------------
    def _adb_bootstrap(self, shell: str) -> str:
        adb = str(getattr(self, "adb_path", "") or "").strip()
        if shell == "bat":
            lines = [
                "@echo off",
                "REM Undo file written by Debloater. Run it after turning USB debugging back on.",
                "set ADB=adb",
            ]
            if adb:
                safe = adb.replace("%", "%%")
                lines.append(f'if exist "{safe}" set ADB="{safe}"')
            lines.append('if "%~1"=="" (echo This file undoes the changes made by Debloater.)')
            lines.append("")
            return "\r\n".join(lines)
        lines = [
            "#!/bin/sh",
            "# Undo file written by Debloater. Run it after turning USB debugging back on.",
            "ADB=adb",
        ]
        if adb:
            lines.append(f'if [ -x "{adb}" ]; then ADB="{adb}"; fi')
        lines.append("")
        return "\n".join(lines)

    def rebuild_rollback_files(self) -> None:
        shown = [entry for entry in self.undo if entry.get("restorable", True)]
        bat = [self._adb_bootstrap("bat")]
        sh = [self._adb_bootstrap("sh")]
        for entry in reversed(shown):
            for command in entry.get("undo_shell", []):
                if entry.get("su"):
                    # Quote the whole "su -c '...'" string so adb passes it to the phone intact.
                    bat.append(f'%ADB% shell "{command}"')
                    sh.append(f'"$ADB" shell "{command}"')
                    continue
                bat.append(f"%ADB% shell {command}")
                sh.append(f'"$ADB" shell {command}')
            for command in entry.get("undo_shell_direct", []):
                # settings put is still an adb shell command
                bat.append(f"%ADB% shell {command}")
                sh.append(f'"$ADB" shell {command}')
        if len(shown) == 0:
            bat.append("echo Nothing to undo.")
            sh.append('echo "Nothing to undo."')
        bat.append("")
        sh.append("")
        bat.append("pause")
        write_text(self.directory / "rollback.bat", "\r\n".join(bat), newline="\r\n")
        write_text(self.directory / "rollback.sh", "\n".join(sh), newline="\n")
        try:
            (self.directory / "rollback.sh").chmod(0o755)
        except OSError:
            pass

    def append_undo(self, entry: dict) -> None:
        self.undo.append(entry)
        write_text(self.directory / "undo_records.json", json.dumps(self.undo, indent=2))
        self.rebuild_rollback_files()

    def drop_plain_disable_undo(self, package: str) -> None:
        """Forget the non-su "pm enable" undo entries for a package.

        Used after su disabled it: the shell was refused the disable, so it would be
        refused the enable too, and the su entry already restores it.
        """
        kept = [entry for entry in self.undo
                if not (entry.get("package") == package and entry.get("action") == "disable"
                        and not entry.get("su"))]
        if len(kept) == len(self.undo):
            return
        self.undo[:] = kept
        write_text(self.directory / "undo_records.json", json.dumps(self.undo, indent=2))
        self.rebuild_rollback_files()

    def append_log(self, package: str, action: str, result: str, detail: str = "") -> None:
        path = self.directory / "removal_log.csv"
        new = not path.exists()
        buffer = io.StringIO()
        writer = csv.writer(buffer, lineterminator="\n")
        if new:
            writer.writerow(["time", "package_or_setting", "action", "result", "detail"])
        writer.writerow([now_iso(), package, action, result, detail.replace("\n", " ")[:500]])
        with path.open("a", encoding="utf-8", newline="") as handle:
            handle.write(buffer.getvalue())

    def write_json(self, name: str, data) -> Path:
        path = self.directory / name
        write_text(path, json.dumps(data, indent=2))
        return path

    def read_json(self, name: str):
        path = self.directory / name
        if not path.exists():
            return None
        return json.loads(path.read_text(encoding="utf-8"))

    def save_raw(self, name: str, text: str) -> Path:
        path = self.directory / name
        write_text(path, text + ("\n" if text and not text.endswith("\n") else ""))
        return path


class AppState:
    def __init__(self, session: Session | None = None, demo: bool = False):
        self.session = session or Session.create()
        self.session.adb_path = ""
        self.jobs = JobManager()
        self.demo = demo
        self.phase = "idle"  # idle | connected | scanned | applied | restarted | reported
        self.adb_path: str | None = None
        self.devices: list[dict] = []
        self.serial: str | None = None
        self.scan: dict | None = None
        self.plan: dict | None = None
        self.uad_meta: dict | None = None
        self.apply_summary: dict | None = None
        self.undo_summary: dict | None = None
        self.restart_summary: dict | None = None
        self.report: dict | None = None
        self.optimize_summary: dict | None = None
        self.started_at = now_iso()
        self.last_scan_at: str | None = None
        self.settings_path = app_data_dir() / "settings.json"
        self.settings = self._load_settings()
        if demo:
            self.adb_path = "Demo mode (no ADB)"
            self.serial = "DEMO"
            self.devices = [{
                "serial": "DEMO", "state": "device", "product": "demo",
                "model": "Galaxy S23 (demo)", "device": "demo", "transport_id": "0",
            }]
            self.phase = "connected"
        elif self.settings.get("adb_path"):
            self.adb_path = self.settings["adb_path"]

    def _load_settings(self) -> dict:
        try:
            return json.loads(self.settings_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def save_settings(self) -> None:
        write_text(self.settings_path, json.dumps(self.settings, indent=2))

    def set_adb(self, path: str | None) -> None:
        self.adb_path = path
        self.session.adb_path = path or ""
        if path:
            self.settings["adb_path"] = path
        else:
            self.settings.pop("adb_path", None)
        self.save_settings()
        self.session.rebuild_rollback_files()

    def reset_scan(self) -> None:
        self.scan = None
        self.plan = None
        self.uad_meta = None
        self.apply_summary = None
        self.undo_summary = None
        self.restart_summary = None
        self.report = None
        self.optimize_summary = None
        self.phase = "connected" if self.serial else "idle"

    def summary(self) -> dict:
        device = (self.scan or {}).get("device") or {}
        public_device = {
            key: device.get(key)
            for key in ("manufacturer", "brand", "model", "market_name", "android", "sdk", "skin", "carrier", "low_ram")
            if device.get(key) not in (None, "")
        }
        return {
            "phase": self.phase,
            "version": __version__,
            "started_at": self.started_at,
            "session": self.session.directory.name,
            "demo": self.demo,
            "adb_path": self.adb_path,
            "serial": self.serial,
            "devices": [
                {
                    "model": item.get("model") or item.get("device") or "Android phone",
                    "state": item.get("state"),
                    "selected": item.get("serial") == self.serial,
                    "serial": item.get("serial"),
                    "serial_tail": (item.get("serial") or "")[-4:],
                }
                for item in self.devices
            ],
            "device": public_device,
            "scan_counts": (self.scan or {}).get("counts"),
            "uad": self.uad_meta,
            "blocked": (self.scan or {}).get("blocked"),
            "plan": self.plan,
            "apply_summary": self.apply_summary,
            "undo_summary": self.undo_summary,
            "restart_summary": self.restart_summary,
            "report": self.report,
            "optimize_summary": self.optimize_summary,
            "job": self.jobs.current.as_dict() if self.jobs.current else None,
            "files": sorted(path.name for path in self.session.directory.iterdir() if path.is_file()) if self.session.directory.exists() else [],
        }
