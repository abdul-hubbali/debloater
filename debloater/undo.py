"""Execute the recorded undo commands in reverse order."""

from __future__ import annotations

import shlex
from datetime import datetime

from .adb import Adb
from .work import Job, Session


def undo_all(adb: Adb, session: Session, job: Job) -> dict:
    if not session.undo:
        raise RuntimeError("There is nothing to undo in this session.")
    results: list[dict] = []
    skipped: list[dict] = []
    todo = list(reversed(session.undo))
    total = max(1, len(todo))
    job.log(f"Undoing {len(todo)} recorded change(s)", 5)
    for index, entry in enumerate(todo):
        progress = 5 + int(85 * index / total)
        name = entry.get("name") or entry.get("package") or "change"
        if not entry.get("restorable", True):
            skipped.append({"pkg": entry.get("package"), "name": name, "note": entry.get("note", "")})
            job.log(f"Skipped (cannot be restored): {name}", progress)
            continue
        job.log(f"Undo: {name}", progress)
        ok = True
        details: list[str] = []
        for command in entry.get("undo_shell", []):
            if entry.get("su"):
                # Already a complete "su -c '...'" string; keep its quoting intact.
                result = adb.shell(command, timeout=90)
            else:
                try:
                    parts = shlex.split(command)
                except ValueError:
                    parts = command.split()
                result = adb.shell(*parts, timeout=60)
            text = (result.output or "").strip()
            details.append(text)
            if not result.ok or any(word in text.lower() for word in ("failure", "exception", "error:", "unknown command")):
                ok = False
        status = "Success" if ok else "Failed"
        session.append_log(entry.get("package", "?"), "undo", status, " | ".join(details)[:500])
        results.append({"pkg": entry.get("package"), "name": name, "status": status,
                        "detail": " | ".join(details)[:500]})
        entry["undone_at"] = datetime.now().astimezone().isoformat(timespec="seconds")
    session.write_json("undo_records.json", session.undo)
    summary = {
        "counts": {
            "restored": sum(1 for item in results if item["status"] == "Success"),
            "failed": sum(1 for item in results if item["status"] == "Failed"),
            "skipped": len(skipped),
        },
        "results": results,
        "skipped": skipped,
    }
    session.write_json("undo_summary.json", summary)
    job.log("Undo finished", 95)
    return summary
