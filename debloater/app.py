"""HTTP server for the local browser GUI."""

from __future__ import annotations

import json
import mimetypes
import re
import secrets
import zipfile
import threading
import webbrowser
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

from . import APP_NAME, __version__
from . import themes
from .update import apply_update, check_update, manual_reason
from .platform_tools import install as install_platform_tools, installed_path
from .adb import Adb, AdbError, adb_install_hint
from .animations import AnimationError, read_scales, set_scales
from .apply import ApplyError, apply_selection
from .catalog import ANIMATION_MAX, ANIMATION_MIN, build_plan, items_by_id
from .demo import UAD as DEMO_UAD
from .demo import demo_scan
from .finish import VerifyError, collect_after, restart_phone
from .optimize import OptimizeError, append_to_report as append_optimize_to_report, run_optimize
from .scan import ScanError, scan_phone
from .uad import load_uad
from .undo import undo_all
from .utils import app_data_dir, resource_dir, write_text
from .work import AppState, now_iso


def _review_markdown(plan: dict) -> str:
    lines = [
        "# Review list",
        "",
        "| ID | App | Package | Action | Risk |",
        "|---|---|---|---|---|",
    ]
    for section in plan.get("sections", []):
        for group in section.get("groups", []):
            for item in group.get("items", []):
                if item.get("kind") == "manual":
                    continue
                lines.append(
                    f"| {item.get('id')} | {item.get('name')} | `{item.get('pkg')}` | "
                    f"{item.get('action')} | {item.get('risk')} |"
                )
    lines += ["", "Generated locally by Debloater. Nothing here has been changed yet.", ""]
    return "\n".join(lines)


class ApiError(Exception):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


class DebloaterServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, address, handler, state: AppState, token: str, demo: bool = False):
        super().__init__(address, handler)
        self.state = state
        self.token = token
        self.demo = demo
        self.shutdown_requested = threading.Event()

    @property
    def port(self) -> int:
        return self.server_address[1]


class Handler(BaseHTTPRequestHandler):
    server: DebloaterServer

    def log_message(self, fmt, *args):  # quieter console
        return

    # -- helpers -----------------------------------------------------------
    def _headers(self, status: int = 200, content_type: str = "application/json; charset=utf-8",
                 extra: dict | None = None) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; style-src 'self'; script-src 'self'; img-src 'self' data:; "
            "connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'",
        )
        if extra:
            for key, value in extra.items():
                self.send_header(key, value)
        self.end_headers()

    def _json(self, data, status: int = 200) -> None:
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self._headers(status)
        self.wfile.write(body)

    def _error(self, message: str, status: int = 400) -> None:
        self._json({"error": message}, status)

    def _host_ok(self) -> bool:
        host = (self.headers.get("Host") or "").split(":")[0].lower()
        return host in {"127.0.0.1", "localhost", "[::1]", "::1"}

    def _token_ok(self, query: dict | None = None) -> bool:
        supplied = self.headers.get("X-Debloater-Token") or ""
        if not supplied and query:
            supplied = (query.get("token") or [""])[0]
        return bool(supplied) and secrets.compare_digest(supplied, self.server.token)

    def _body(self) -> dict:
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = 0
        if length > 2_000_000:
            raise ApiError("Request is too large.", 413)
        raw = self.rfile.read(length) if length else b"{}"
        try:
            data = json.loads(raw.decode("utf-8") or "{}")
        except (ValueError, UnicodeDecodeError):
            raise ApiError("Invalid JSON request.")
        if not isinstance(data, dict):
            raise ApiError("Request must be a JSON object.")
        return data

    def _adb(self) -> Adb:
        state = self.server.state
        if not state.adb_path:
            raise ApiError(adb_install_hint())
        adb = Adb(state.adb_path, state.serial)
        if not state.serial:
            raise ApiError("No phone is selected. Detect and connect a phone first.")
        return adb

    # -- routes ------------------------------------------------------------
    def do_GET(self):
        try:
            self._route_get()
        except ApiError as exc:
            self._error(str(exc), exc.status)
        except Exception as exc:
            self._error(f"Unexpected error: {exc}", 500)

    def do_POST(self):
        try:
            self._route_post()
        except ApiError as exc:
            self._error(str(exc), exc.status)
        except Exception as exc:
            self._error(f"Unexpected error: {exc}", 500)

    def _route_get(self):
        if not self._host_ok():
            self._error("Invalid Host header.", 403)
            return
        parsed = urlparse(self.path)
        path = unquote(parsed.path)
        query = parse_qs(parsed.query)
        if path == "/":
            self._serve_index()
            return
        if path in {"/static/app.js", "/static/style.css", "/static/theme.js", "/static/figure.js"}:
            self._serve_static(path.rsplit("/", 1)[-1])
            return
        if path == "/themes.css":
            self._headers(200, "text/css; charset=utf-8")
            self.wfile.write(themes.stylesheet().encode("utf-8"))
            return
        if path == "/themes.json":
            self._json({"themes": themes.installed()})
            return
        if path.startswith("/themes/") and path.count("/") == 3:
            _, _, theme_id, name = path.split("/")
            data = themes.asset(theme_id, name)
            if data is None:
                self._error("Not found.", 404)
                return
            self._headers(200, mimetypes.guess_type(name)[0] or "application/octet-stream")
            self.wfile.write(data)
            return
        if path == "/api/catalog":
            if not self._token_ok():
                self._error("Unauthorized.", 401)
                return
            try:
                self._json({"themes": themes.catalog()})
            except (OSError, ValueError, KeyError, TypeError):
                self._error("Could not load the theme list. Check your connection.", 502)
            return
        if path == "/favicon.ico":
            self._headers(204, "image/x-icon")
            return
        if path.startswith("/api/download/"):
            if not self._token_ok(query):
                self._error("Unauthorized.", 401)
                return
            self._serve_download(path.rsplit("/", 1)[-1])
            return
        if path == "/api/state":
            if not self._token_ok():
                self._error("Unauthorized.", 401)
                return
            self._json(self.server.state.summary())
            return
        if path == "/api/job":
            if not self._token_ok():
                self._error("Unauthorized.", 401)
                return
            job_id = (query.get("id") or [""])[0]
            job = self.server.state.jobs.get(job_id)
            if not job:
                raise ApiError("Job not found.", 404)
            self._json(job.as_dict())
            return
        if path.startswith("/api/job/"):
            if not self._token_ok():
                self._error("Unauthorized.", 401)
                return
            job = self.server.state.jobs.get(path.rsplit("/", 1)[-1])
            if not job:
                raise ApiError("Job not found.", 404)
            self._json(job.as_dict())
            return
        if path == "/api/update":
            if not self._token_ok():
                self._error("Unauthorized.", 401)
                return
            self._json(dict(check_update(), manual=manual_reason()))
            return
        if path == "/api/health":
            self._json({"ok": True, "app": APP_NAME, "version": __version__})
            return
        self._error("Not found.", 404)

    def _serve_index(self):
        index = resource_dir() / "web" / "index.html"
        if not index.exists():
            self._error("The web UI files are missing.", 500)
            return
        html = index.read_text(encoding="utf-8").replace("__TOKEN__", self.server.token)
        self._headers(200, "text/html; charset=utf-8")
        self.wfile.write(html.encode("utf-8"))

    def _serve_static(self, name: str):
        base = resource_dir() / "web"
        path = base / name
        if not path.is_file() or path.parent.resolve() != base.resolve():
            self._error("Not found.", 404)
            return
        content_type = mimetypes.guess_type(name)[0] or "application/octet-stream"
        self._headers(200, content_type + ("; charset=utf-8" if content_type.startswith("text/") or content_type.endswith("javascript") else ""))
        self.wfile.write(path.read_bytes())

    def _serve_download(self, name: str):
        safe = Path(name).name
        path = self.server.state.session.directory / safe
        if not path.is_file():
            self._error("File not found.", 404)
            return
        content_type = mimetypes.guess_type(safe)[0] or "application/octet-stream"
        self._headers(200, content_type, {"Content-Disposition": f'attachment; filename="{safe}"'})
        self.wfile.write(path.read_bytes())

    def _route_post(self):
        if not self._host_ok():
            self._error("Invalid Host header.", 403)
            return
        if not self._token_ok():
            self._error("Unauthorized.", 401)
            return
        parsed = urlparse(self.path)
        path = parsed.path
        state = self.server.state
        data = self._body()

        if path == "/api/detect":
            self._detect(data)
            return
        if path == "/api/install-adb":
            self._install_adb(data)
            return
        if path == "/api/adb-path":
            self._set_adb(data)
            return
        if path == "/api/connect":
            self._connect(data)
            return
        if path == "/api/disconnect":
            state.serial = None
            state.devices = []
            state.reset_scan()
            state.phase = "idle"
            self._json(state.summary())
            return
        if path == "/api/scan":
            self._scan(data)
            return
        if path == "/api/refresh-uad":
            self._refresh_uad()
            return
        if path == "/api/apply":
            self._apply(data)
            return
        if path == "/api/restart":
            self._restart()
            return
        if path == "/api/report":
            self._report(data)
            return
        if path == "/api/optimize":
            self._optimize()
            return
        if path == "/api/undo":
            self._undo()
            return
        if path == "/api/animation-read":
            self._animation(None)
            return
        if path == "/api/animation":
            self._animation(data)
            return
        if path == "/api/apply-update":
            job = self.server.state.jobs.current
            if job and job.status == "running":
                raise ApiError("Wait for the current operation to finish, then update.")
            try:
                self._json({"version": apply_update()})
            except (OSError, ValueError, SyntaxError, zipfile.BadZipFile) as exc:
                raise ApiError(f"The update was not installed. {exc}")
            return
        if path in ("/api/themes/install", "/api/themes/remove"):
            theme_id = str(data.get("id", ""))
            try:
                if path.endswith("install"):
                    themes.install(theme_id)
                else:
                    themes.remove(theme_id)
            except (OSError, ValueError, KeyError, TypeError) as exc:
                raise ApiError(f"The theme was not installed. {exc}")
            self._json({"ok": True})
            return
        if path == "/api/quit":
            self._json({"ok": True})
            threading.Thread(target=self.server.shutdown, daemon=True).start()
            return
        self._error("Not found.", 404)

    # -- API implementations ----------------------------------------------
    def _require_real_phone(self, state: AppState) -> None:
        if state.demo:
            raise ApiError("Demo mode is read-only. Start Debloater without --demo to use a real phone.")

    def _detect(self, data: dict):
        state = self.server.state
        self._require_real_phone(state)
        explicit = (data.get("path") or state.adb_path or "").strip() or None
        adb = Adb.discover(explicit)
        if not adb:
            raise ApiError(adb_install_hint())
        try:
            version = adb.version()
            devices = adb.devices()
            adb.start_server()
        except AdbError as exc:
            raise ApiError(str(exc))
        state.set_adb(adb.executable)
        state.devices = devices
        usable = [device for device in devices if device["state"] == "device"]
        if len(usable) == 1:
            state.serial = usable[0]["serial"]
        elif state.serial and not any(device["serial"] == state.serial for device in usable):
            state.serial = None
        state.phase = "connected" if state.serial else "idle"
        self._json({"ok": True, "version": version, "state": state.summary()})

    def _install_adb(self, data: dict):
        self._require_real_phone(self.server.state)
        if data.get("consent") is not True:
            raise ApiError("Tick the consent box before installing.")
        replace = data.get("replace") is True
        current = self.server.state.adb_path or installed_path()
        if not current:
            found = Adb.discover()
            current = found.executable if found else None
        if current and not replace:
            self._json({"installed": True, "path": str(current)})
            return
        try:
            path = install_platform_tools(replace=replace, running=current)
        except (OSError, ValueError, zipfile.BadZipFile) as exc:
            raise ApiError(f"Could not install platform-tools: {exc}")
        self._set_adb({"path": str(path)})

    def _set_adb(self, data: dict):
        state = self.server.state
        self._require_real_phone(state)
        value = (data.get("path") or "").strip()
        if not value:
            state.set_adb(None)
            self._json({"ok": True, "state": state.summary()})
            return
        adb = Adb.discover(value)
        if not adb:
            raise ApiError("That path does not point to an adb executable.")
        try:
            version = adb.version()
        except AdbError as exc:
            raise ApiError(str(exc))
        state.set_adb(adb.executable)
        self._json({"ok": True, "version": version, "state": state.summary()})

    def _connect(self, data: dict):
        state = self.server.state
        self._require_real_phone(state)
        adb = Adb.discover(state.adb_path)
        if not adb:
            raise ApiError(adb_install_hint())
        try:
            devices = adb.devices()
        except AdbError as exc:
            raise ApiError(str(exc))
        state.devices = devices
        serial = (data.get("serial") or "").strip()
        if serial:
            chosen = next((device for device in devices if device["serial"] == serial), None)
            if not chosen:
                raise ApiError("That phone is not in the device list. Reconnect it and try again.")
            if chosen["state"] != "device":
                raise ApiError(f"Phone state is '{chosen['state']}'. Unlock it and tap Allow on the USB debugging prompt.")
            state.serial = serial
        else:
            usable = [device for device in devices if device["state"] == "device"]
            if len(usable) == 1:
                state.serial = usable[0]["serial"]
            elif not usable:
                unauthorized = any(device["state"] == "unauthorized" for device in devices)
                if unauthorized:
                    raise ApiError("The phone is unauthorized. Unlock it and tap Allow on the USB debugging prompt, then try again.")
                raise ApiError("No phone found. Connect a data-capable USB cable, set USB mode to File transfer, and turn on USB debugging.")
            else:
                raise ApiError("More than one phone is connected. Choose one from the list.")
        state.reset_scan()
        state.phase = "connected"
        self._json({"ok": True, "state": state.summary()})

    def _scan(self, data: dict):
        state = self.server.state
        if state.demo:
            job = state.jobs.start("scan", self._run_demo_scan)
            self._json({"job": job.as_dict()})
            return
        adb = self._adb()
        refresh = bool(data.get("refresh_uad"))
        job = state.jobs.start("scan", self._run_scan, adb, refresh)
        self._json({"job": job.as_dict()})

    def _remember_plan(self, scan: dict, plan: dict) -> None:
        state = self.server.state
        state.scan = scan
        state.plan = plan
        state.last_scan_at = now_iso()
        state.phase = "scanned"
        state.session.write_json("scan.json", scan)
        state.session.write_json("plan.json", plan)
        write_text(state.session.directory / "review.md", _review_markdown(plan))

    def _run_demo_scan(self, job):
        job.log("Loading the sample phone", 25)
        scan = demo_scan()
        meta = {"count": len(DEMO_UAD), "source": "demo", "updated": "", "error": "", "url": ""}
        plan = build_plan(scan, DEMO_UAD, meta)
        plan["demo"] = True
        job.log("Sample review list ready", 80)
        self._remember_plan(scan, plan)
        return {"scan": scan, "plan": plan, "state": self.server.state.summary()}

    def _run_scan(self, job, adb: Adb, refresh: bool):
        state = self.server.state
        try:
            state.reset_scan()
            scan = scan_phone(adb, state.session.directory, job)
            uad, meta = load_uad(app_data_dir() / "cache", refresh=refresh, job=job)
            state.uad_meta = meta
            plan = build_plan(scan, uad, meta)
            self._remember_plan(scan, plan)
            job.log("Review list ready", 80)
            return {"scan": scan, "plan": plan, "state": state.summary()}
        except (ScanError, AdbError, ApplyError) as exc:
            state.reset_scan()
            state.phase = "connected"
            raise RuntimeError(str(exc))

    def _refresh_uad(self):
        state = self.server.state
        if not state.scan or not state.plan:
            raise ApiError("Scan the phone first.")

        if state.demo:
            def demo_target(job):
                meta = {"count": len(DEMO_UAD), "source": "demo", "updated": "", "error": "", "url": ""}
                plan = build_plan(state.scan, DEMO_UAD, meta)
                plan["demo"] = True
                state.uad_meta = meta
                state.plan = plan
                state.session.write_json("plan.json", plan)
                write_text(state.session.directory / "review.md", _review_markdown(plan))
                job.log("Demo review list updated", 90)
                return {"plan": plan, "uad": meta, "state": state.summary()}

            job = state.jobs.start("refresh-uad", demo_target)
            self._json({"job": job.as_dict()})
            return

        adb = self._adb()  # noqa: F841 - keeps the no-phone error consistent

        def target(job):
            uad, meta = load_uad(app_data_dir() / "cache", refresh=True, job=job)
            plan = build_plan(state.scan, uad, meta)
            state.uad_meta = meta
            state.plan = plan
            state.session.write_json("plan.json", plan)
            write_text(state.session.directory / "review.md", _review_markdown(plan))
            job.log("Review list updated", 90)
            return {"plan": plan, "uad": meta, "state": state.summary()}

        job = state.jobs.start("refresh-uad", target)
        self._json({"job": job.as_dict()})

    def _apply(self, data: dict):
        state = self.server.state
        self._require_real_phone(state)
        if not state.plan or not state.scan:
            raise ApiError("Scan the phone first.")
        if state.scan.get("blocked"):
            raise ApiError(state.scan["blocked"])
        if state.phase not in {"scanned"}:
            raise ApiError("This review was already applied. Scan again for another round.")
        adb = self._adb()
        valid = items_by_id(state.plan)
        ids = data.get("ids") or []
        if not isinstance(ids, list) or not all(isinstance(value, str) for value in ids):
            raise ApiError("ids must be a list of item ids.")
        unknown = [value for value in ids if value not in valid]
        if unknown:
            raise ApiError("Unknown selection: " + ", ".join(unknown[:5]))
        selected = [valid[value] for value in ids if valid[value].get("kind") != "manual"]
        if not selected:
            raise ApiError("Select at least one change.")
        policy = data.get("policy") or "restrict"
        if policy not in {"restrict", "leave"}:
            raise ApiError("policy must be 'restrict' or 'leave'.")
        su_ids = data.get("su_ids") or []
        if not isinstance(su_ids, list) or not all(isinstance(value, str) for value in su_ids):
            raise ApiError("su_ids must be a list of item ids.")
        for value in su_ids:
            item = valid.get(value)
            if value not in ids or not item:
                raise ApiError(f"su can only be used for selected apps: {value}")
            if not item.get("su_eligible"):
                raise ApiError(f"su is not available for {item.get('name') or value}. "
                               "It is only offered for preinstalled apps that are disabled or removed.")
        animation_scale = data.get("animation_scale")
        if any(item.get("kind") == "animation" for item in selected):
            if isinstance(animation_scale, bool) or not isinstance(animation_scale, (int, float)):
                raise ApiError("animation_scale is required (a number) when Animation speed is selected.")
            if not (ANIMATION_MIN <= animation_scale <= ANIMATION_MAX):
                raise ApiError(f"animation_scale must be between {ANIMATION_MIN:g} and {ANIMATION_MAX:g}.")
        else:
            animation_scale = None
        state.phase = "applying"
        try:
            job = state.jobs.start(
                "apply", self._run_apply, adb, state.plan, state.scan,
                [value for value in ids], policy, list(dict.fromkeys(su_ids)), animation_scale,
            )
        except Exception:
            state.phase = "scanned"
            raise
        self._json({"job": job.as_dict()})

    def _run_apply(self, job, adb: Adb, plan: dict, scan: dict, ids: list[str], policy: str,
                   su_ids: list[str] | None = None, animation_scale: float | None = None):
        state = self.server.state
        try:
            summary = apply_selection(adb, state.session, plan, scan, ids, policy, job, su_ids,
                                      animation_scale)
            state.apply_summary = summary
            state.phase = "applied"
            job.log("Now restart the phone and test the basics", 85)
            return {"summary": summary, "state": state.summary()}
        except (ApplyError, AdbError) as exc:
            state.phase = "scanned"
            raise RuntimeError(str(exc))

    def _restart(self):
        state = self.server.state
        self._require_real_phone(state)
        if not state.apply_summary or not state.scan:
            raise ApiError("Apply the selected changes first.")
        adb = self._adb()
        job = state.jobs.start("restart", self._run_restart, adb)
        self._json({"job": job.as_dict()})

    def _run_restart(self, job, adb: Adb):
        state = self.server.state
        try:
            result = restart_phone(adb, state.session, state.scan, state.apply_summary, job)
            state.restart_summary = result
            state.phase = "restarted"
            return {"restart": result, "state": state.summary()}
        except (VerifyError, AdbError) as exc:
            raise RuntimeError(str(exc))

    def _report(self, data: dict):
        state = self.server.state
        self._require_real_phone(state)
        if not state.scan or not state.plan:
            raise ApiError("Scan the phone first.")
        if state.phase not in {"applied", "restarted", "reported"}:
            raise ApiError("Apply the selected changes first.")
        adb = self._adb()
        restarted = state.phase in {"restarted", "reported"}
        min_uptime = int(data.get("min_uptime", 180))
        job = state.jobs.start("report", self._run_report, adb, restarted, min_uptime)
        self._json({"job": job.as_dict()})

    def _run_report(self, job, adb: Adb, restarted: bool, min_uptime: int):
        state = self.server.state
        try:
            report = collect_after(adb, state.session, state.scan, state.plan,
                                   state.apply_summary, job, min_uptime=min_uptime,
                                   restarted=restarted)
            if state.optimize_summary:  # a rebuilt report keeps the optional step's result
                append_optimize_to_report(state.session, state.optimize_summary)
                report = {**report, "optimize": state.optimize_summary}
            state.report = report
            state.phase = "reported"
            job.log("Report ready", 99)
            return {"report": report, "state": state.summary()}
        except (VerifyError, AdbError) as exc:
            raise RuntimeError(str(exc))

    def _optimize(self):
        state = self.server.state
        self._require_real_phone(state)
        if state.phase != "reported" or not state.report:
            raise ApiError("Optimizing is the last step. Build the report first.")
        if state.optimize_summary:
            raise ApiError("Apps were already optimized in this round. Scan again for another round.")
        adb = self._adb()
        job = state.jobs.start("optimize", self._run_optimize, adb)
        self._json({"job": job.as_dict()})

    def _run_optimize(self, job, adb: Adb):
        state = self.server.state
        try:
            summary = run_optimize(adb, state.session, state.scan, state.apply_summary, state.report, job)
        except (OptimizeError, AdbError) as exc:
            raise RuntimeError(str(exc))
        state.optimize_summary = summary
        state.report = {**state.report, "optimize": summary}
        return {"optimize": summary, "state": state.summary()}

    def _animation(self, data: dict | None):
        """Read (data is None) or set the three animation scales. Quick, so no background job."""
        state = self.server.state
        self._require_real_phone(state)
        if state.jobs.current and state.jobs.current.status == "running":
            raise ApiError("Another operation is still running. Wait for it to finish.")
        adb = self._adb()
        try:
            if data is None:
                self._json({"values": read_scales(adb)})
                return
            if "scale" not in data:
                raise ApiError("scale is required.")
            result = set_scales(adb, state.session, data["scale"])
        except AnimationError as exc:
            raise ApiError(str(exc))
        except AdbError as exc:
            raise ApiError(str(exc))
        self._json(result)

    def _undo(self):
        state = self.server.state
        self._require_real_phone(state)
        if not state.session.undo:
            raise ApiError("There is nothing to undo in this session.")
        adb = self._adb()
        job = state.jobs.start("undo", self._run_undo, adb)
        self._json({"job": job.as_dict()})

    def _run_undo(self, job, adb: Adb):
        state = self.server.state
        try:
            summary = undo_all(adb, state.session, job)
            state.undo_summary = summary
            state.phase = "undone"
            return {"undo": summary, "state": state.summary()}
        except (AdbError, RuntimeError) as exc:
            raise RuntimeError(str(exc))


def serve(state: AppState | None = None, host: str = "127.0.0.1", port: int = 8765,
          open_browser: bool = True, demo: bool = False) -> None:
    state = state or AppState(demo=demo)
    token = secrets.token_urlsafe(24)
    server = DebloaterServer((host, port), Handler, state, token, demo)
    url = f"http://{host}:{server.port}/"
    print(f"{APP_NAME} {__version__} is running at {url}")
    print(f"Session files: {state.session.directory}")
    print("Press Ctrl+C to stop.")
    if open_browser:
        threading.Timer(0.6, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever(poll_interval=0.4)
    except KeyboardInterrupt:
        print("\nStopping...")
    finally:
        server.server_close()
