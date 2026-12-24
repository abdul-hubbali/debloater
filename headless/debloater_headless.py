"""Terminal-only (headless) front end for Debloater.

Same engine as the browser app (scan, UAD-ng check, review list, apply with
undo files, restart, report), driven from a terminal. No browser, no display,
no extra Python packages. Works over SSH.
"""

from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from debloater import APP_NAME, __version__  # noqa: E402
from debloater.adb import Adb, AdbError, adb_install_hint  # noqa: E402
from debloater.app import _review_markdown  # noqa: E402
from debloater.apply import ApplyError, apply_selection  # noqa: E402
from debloater.catalog import ANIMATION_MAX, ANIMATION_MIN  # noqa: E402
from debloater.catalog import build_plan, items_by_id  # noqa: E402
from debloater.demo import UAD as DEMO_UAD  # noqa: E402
from debloater.demo import demo_scan  # noqa: E402
from debloater.finish import VerifyError, collect_after, restart_phone  # noqa: E402
from debloater.optimize import OptimizeError, run_optimize  # noqa: E402
from debloater.scan import ScanError, scan_phone  # noqa: E402
from debloater.uad import load_uad  # noqa: E402
from debloater.undo import undo_all  # noqa: E402
from debloater.utils import app_data_dir, write_text  # noqa: E402
from debloater.work import AppState, Job, Session  # noqa: E402

EXIT_OK, EXIT_FAILED_CHANGES, EXIT_USAGE, EXIT_BLOCKED, EXIT_INTERRUPTED = 0, 1, 2, 3, 130


# --------------------------------------------------------------------------
# Small terminal helpers
# --------------------------------------------------------------------------

def say(text: str = "") -> None:
    print(text, flush=True)


def err(text: str) -> None:
    print(text, file=sys.stderr, flush=True)


def width() -> int:
    return max(60, min(shutil.get_terminal_size((100, 24)).columns, 120))


def clip(text: str, size: int) -> str:
    text = " ".join(str(text or "").split())
    return text if len(text) <= size else text[: max(1, size - 1)] + "~"


class CliJob(Job):
    """A Job that prints its progress lines as they happen."""

    def log(self, message: str, progress: int | None = None) -> None:
        super().log(message, progress)
        tag = f"{self.progress:3d}%" if progress is not None else "    "
        say(f"  {tag}  {message}")


class Prompter:
    def __init__(self, interactive: bool):
        self.interactive = interactive

    def ask(self, question: str, default: str = "") -> str:
        if not self.interactive:
            return default
        try:
            answer = input(question).strip()
        except EOFError:
            return default
        return answer or default

    def yes(self, question: str, default: bool = False) -> bool:
        hint = "[Y/n]" if default else "[y/N]"
        answer = self.ask(f"{question} {hint} ", "y" if default else "n").lower()
        return answer in {"y", "yes"}


# --------------------------------------------------------------------------
# Plan helpers
# --------------------------------------------------------------------------

def plan_rows(plan: dict) -> list[tuple[str, dict, dict]]:
    """(section title, group, item) for every selectable item."""
    rows = []
    for section in plan.get("sections", []):
        for group in section.get("groups", []):
            for item in group.get("items", []):
                if item.get("kind") != "manual":
                    rows.append((section.get("title", ""), group, item))
    return rows


def preset_ids(plan: dict, name: str) -> list[str]:
    levels = {"minimal": {1}, "recommended": {1, 2}}.get(name, set())
    return [item["id"] for _s, _g, item in plan_rows(plan) if int(item.get("level") or 0) in levels]


def print_plan(plan: dict, show_all: bool = True) -> None:
    cols = width()
    name_w = max(18, min(34, cols // 3))
    pkg_w = max(20, cols - name_w - 28)
    say("")
    say("Review list.  Mark: * pre-selected by 'minimal', + added by 'recommended', blank = your choice")
    for section in plan.get("sections", []):
        groups = [g for g in section.get("groups", []) if g.get("items")]
        if not groups:
            continue
        say("")
        say(f"== {section.get('title', '')} ==")
        if section.get("note"):
            say("   " + clip(section["note"], cols - 4))
        for group in groups:
            say(f"\n -- {group['title']} ({len(group['items'])})")
            for item in group["items"]:
                if item.get("kind") == "manual":
                    say(f"      (manual) {clip(item.get('name'), cols - 18)}")
                    continue
                level = int(item.get("level") or 0)
                mark = "*" if level == 1 else "+" if level == 2 else " "
                say(f"  {mark} {item['id']:<5} {clip(item.get('name'), name_w):<{name_w}} "
                    f"{item.get('action', ''):<9} {clip(item.get('pkg'), pkg_w)}")
    if plan.get("warnings"):
        say("")
        for warning in plan["warnings"]:
            say("Warning: " + clip(warning, cols - 9))
    stats = plan.get("stats", {})
    say("")
    say(f"{stats.get('installed', '?')} apps installed, {stats.get('protected', '?')} protected, "
        f"{stats.get('candidates', '?')} offered.")


def print_item_detail(item: dict) -> None:
    say(f"    {item['name']}  [{item['pkg']}]")
    say(f"      does:    {clip(item.get('summary'), width() - 14)}")
    say(f"      you lose: {clip(item.get('lose'), width() - 16)}")
    if item.get("affects"):
        say(f"      note:    {clip(item.get('affects'), width() - 14)}")


# --------------------------------------------------------------------------
# Steps
# --------------------------------------------------------------------------

def find_adb(args) -> Adb:
    adb = Adb.discover(args.adb or None)
    if not adb:
        err(adb_install_hint())
        err("On Debian/Ubuntu: sudo apt install adb    On Fedora: sudo dnf install android-tools")
        raise SystemExit(EXIT_USAGE)
    try:
        adb.start_server()
        say(f"ADB: {adb.executable}")
        adb.version()
    except AdbError as exc:
        err(str(exc))
        raise SystemExit(EXIT_USAGE)
    return adb


def choose_phone(adb: Adb, args, prompt: Prompter) -> Adb:
    devices = adb.devices()
    if not devices:
        err("No phone found. Connect a data-capable USB cable, set USB mode to File transfer,\n"
            "turn on USB debugging and tap Allow on the phone. Then run this again.")
        raise SystemExit(EXIT_USAGE)
    usable = [d for d in devices if d["state"] == "device"]
    if args.serial:
        match = next((d for d in devices if d["serial"] == args.serial), None)
        if not match:
            err(f"No device with serial {args.serial}. Seen: " + ", ".join(d["serial"] for d in devices))
            raise SystemExit(EXIT_USAGE)
        if match["state"] != "device":
            err(f"Phone state is '{match['state']}'. Unlock it and tap Allow on the USB debugging prompt.")
            raise SystemExit(EXIT_USAGE)
        chosen = match
    elif len(usable) == 1:
        chosen = usable[0]
    elif not usable:
        states = ", ".join(f"{d['serial']} ({d['state']})" for d in devices)
        err(f"No usable phone: {states}. Unlock it and tap Allow on the USB debugging prompt.")
        raise SystemExit(EXIT_USAGE)
    else:
        say("More than one phone is connected:")
        for index, device in enumerate(usable, 1):
            say(f"  {index}  {device.get('model') or device.get('device') or 'phone'}  ({device['serial']})")
        if not prompt.interactive:
            err("Choose one with --serial SERIAL.")
            raise SystemExit(EXIT_USAGE)
        answer = prompt.ask("Number: ")
        if not answer.isdigit() or not 1 <= int(answer) <= len(usable):
            err("Not a valid choice.")
            raise SystemExit(EXIT_USAGE)
        chosen = usable[int(answer) - 1]
    say(f"Phone: {chosen.get('model') or chosen.get('device') or 'Android phone'} ({chosen['serial']})")
    return adb.with_serial(chosen["serial"])


def do_scan(state: AppState, adb: Adb | None, args) -> tuple[dict, dict]:
    job = CliJob("scan")
    if args.demo:
        job.log("Loading the sample phone", 25)
        scan = demo_scan()
        meta = {"count": len(DEMO_UAD), "source": "demo", "updated": "", "error": "", "url": ""}
        plan = build_plan(scan, DEMO_UAD, meta)
        plan["demo"] = True
    else:
        scan = scan_phone(adb, state.session.directory, job)
        uad, meta = load_uad(app_data_dir() / "cache", refresh=args.refresh_uad, job=job)
        plan = build_plan(scan, uad, meta)
    state.scan, state.plan, state.uad_meta = scan, plan, meta
    state.session.write_json("scan.json", scan)
    state.session.write_json("plan.json", plan)
    write_text(state.session.directory / "review.md", _review_markdown(plan))
    device = scan.get("device", {})
    say("")
    say("Phone: " + " ".join(str(v) for v in (device.get("brand"), device.get("market_name") or device.get("model")) if v)
        + (f", Android {device.get('android')}" if device.get("android") else ""))
    return scan, plan


def pick_by_group(plan: dict, prompt: Prompter) -> list[str]:
    chosen: list[str] = []
    for section in plan.get("sections", []):
        for group in section.get("groups", []):
            items = [i for i in group.get("items", []) if i.get("kind") != "manual"]
            if not items:
                continue
            say(f"\n{section.get('title', '')} / {group['title']}: {len(items)} item(s)")
            answer = prompt.ask("  Apply this group? [y]es / [n]o / [s]elect one by one / [d]etails: ", "n").lower()
            if answer == "d":
                for item in items:
                    print_item_detail(item)
                answer = prompt.ask("  Apply this group? [y]es / [n]o / [s]elect one by one: ", "n").lower()
            if answer in {"y", "yes"}:
                chosen += [i["id"] for i in items]
            elif answer in {"s", "select"}:
                for item in items:
                    print_item_detail(item)
                    if prompt.yes("    Apply?", default=False):
                        chosen.append(item["id"])
    return chosen


def parse_ids(text: str, plan: dict) -> list[str]:
    valid = items_by_id(plan)
    ids = [part.strip() for part in text.replace(" ", ",").split(",") if part.strip()]
    unknown = [i for i in ids if i not in valid or valid[i].get("kind") == "manual"]
    if unknown:
        raise ValueError("Unknown item id(s): " + ", ".join(unknown[:8]))
    return ids


def decide_selection(plan: dict, args, prompt: Prompter) -> list[str]:
    if args.select:
        return parse_ids(args.select, plan)
    if args.preset:
        return preset_ids(plan, args.preset)
    if args.animation_scale is not None:
        return []  # an animation-speed-only run: the flag adds that item itself
    if not prompt.interactive:
        raise ValueError("Nothing to apply. Use --preset minimal|recommended or --select IDS (or run in a terminal).")
    minimal, recommended = preset_ids(plan, "minimal"), preset_ids(plan, "recommended")
    say("")
    say("What should be applied?")
    say(f"  1  Minimal      the safest, pre-selected items ({len(minimal)})")
    say(f"  2  Recommended  minimal plus low-risk extras ({len(recommended)})")
    say("  3  Pick group by group")
    say("  4  Type item IDs, e.g. A1,A2,R4")
    say("  q  Quit without changing anything")
    while True:
        answer = prompt.ask("Choice: ", "q").lower()
        if answer == "1":
            return minimal
        if answer == "2":
            return recommended
        if answer == "3":
            return pick_by_group(plan, prompt)
        if answer == "4":
            try:
                return parse_ids(prompt.ask("IDs: "), plan)
            except ValueError as exc:
                err(str(exc))
                continue
        if answer in {"q", "quit", ""}:
            return []
        say("Please enter 1, 2, 3, 4 or q.")


def choose_su_apps(valid: dict, ids: list[str], args, prompt: Prompter) -> list[str]:
    """Which selected apps may be disabled with su if the normal disable fails (opt-in, per app)."""
    eligible = [i for i in ids if valid[i].get("su_eligible")]
    if args.su_for:
        wanted = {p.strip() for p in args.su_for.split(",") if p.strip()}
        by_pkg = {valid[i].get("pkg"): i for i in ids}
        missing = sorted(wanted - set(by_pkg))
        if missing:
            raise ValueError("--su-for names apps that are not selected: " + ", ".join(missing))
        bad = sorted(p for p in wanted if by_pkg[p] not in eligible)
        if bad:
            raise ValueError("su is only offered for preinstalled apps that are disabled or removed. Not eligible: "
                             + ", ".join(bad))
        return [by_pkg[p] for p in sorted(wanted)]
    if not eligible or not prompt.interactive or args.yes:
        return []
    say("")
    say("Optional: for rooted phones, su can disable an app that the phone refuses to disable normally.")
    say("It is never used to uninstall. These selected apps are eligible:")
    for item_id in eligible:
        say(f"  {item_id:<5} {clip(valid[item_id].get('name'), 32):<32} {valid[item_id].get('pkg')}")
    answer = prompt.ask("Item IDs that may use su (comma-separated, blank for none): ", "")
    picked = [part.strip() for part in answer.replace(" ", ",").split(",") if part.strip()]
    unknown = [i for i in picked if i not in eligible]
    if unknown:
        raise ValueError("Not eligible for su: " + ", ".join(unknown[:8]))
    return list(dict.fromkeys(picked))


def choose_animation_scale(valid: dict, ids: list[str], args, prompt: Prompter) -> float | None:
    """The animation speed to apply, when the Animation speed item is part of the selection."""
    item_ids = [i for i in ids if valid[i].get("kind") == "animation"]
    if not item_ids:
        return None
    lo, hi = ANIMATION_MIN, ANIMATION_MAX
    scale = args.animation_scale
    if scale is None:
        if not prompt.interactive:
            raise ValueError("Animation speed is selected but no value was given. Add --animation-scale 0.5 (0 to 2).")
        answer = prompt.ask(f"Animation speed, {lo:g} (off) to {hi:g}; 1 is normal, 0.5 is twice as fast [0.5]: ", "0.5")
        try:
            scale = float(answer)
        except ValueError:
            raise ValueError(f"Not a number: {answer!r}")
    if not (lo <= scale <= hi):
        raise ValueError(f"The animation speed must be between {lo:g} and {hi:g}.")
    return scale


def apply_flow(state: AppState, adb: Adb, args, prompt: Prompter) -> int:
    plan, scan = state.plan, state.scan
    if scan.get("blocked"):
        err(scan["blocked"])
        return EXIT_BLOCKED
    try:
        ids = decide_selection(plan, args, prompt)
    except ValueError as exc:
        err(str(exc))
        return EXIT_USAGE
    if args.exclude:
        skip = {p.strip() for p in args.exclude.split(",") if p.strip()}
        valid = items_by_id(plan)
        ids = [i for i in ids if valid[i].get("pkg") not in skip]
    if args.animation_scale is not None:
        animation_id = next((i for i, entry in items_by_id(plan).items() if entry.get("kind") == "animation"), None)
        if animation_id is None:
            err("This review list has no Animation speed item.")
            return EXIT_USAGE
        ids.append(animation_id)
    ids = list(dict.fromkeys(ids))
    if not ids:
        say("Nothing selected. No changes were made.")
        return EXIT_OK

    valid = items_by_id(plan)
    say("")
    say(f"About to apply {len(ids)} change(s):")
    for item_id in ids:
        item = valid[item_id]
        say(f"  {item_id:<5} {clip(item.get('name'), 32):<32} {item.get('action', ''):<9} {item.get('pkg')}")
    try:
        animation_scale = choose_animation_scale(valid, ids, args, prompt)
        su_ids = choose_su_apps(valid, ids, args, prompt)
    except ValueError as exc:
        err(str(exc))
        return EXIT_USAGE

    say("")
    say("Undo files are written before each change. Policy for apps that refuse to disable: " + args.policy)
    if animation_scale is not None:
        say(f"Animation speed will be set to {animation_scale:g}x (1 is normal).")
    if su_ids:
        say("su fallback (disable only, never uninstall) allowed for: "
            + ", ".join(valid[i].get("pkg", i) for i in su_ids))
    if not args.yes:
        if not prompt.interactive:
            err("Refusing to change the phone without confirmation. Add --yes to confirm in scripts.")
            return EXIT_USAGE
        if not prompt.yes("Apply these changes?", default=False):
            say("Cancelled. No changes were made.")
            return EXIT_OK

    say("")
    job = CliJob("apply")
    try:
        summary = apply_selection(adb, state.session, plan, scan, ids, args.policy, job, su_ids, animation_scale)
    except (ApplyError, AdbError) as exc:
        err(f"Apply stopped: {exc}")
        return EXIT_FAILED_CHANGES
    state.apply_summary, state.phase = summary, "applied"

    counts = summary.get("counts", {})
    say("")
    say("Result: " + ", ".join(f"{v} {k}" for k, v in counts.items() if v))
    for entry in summary.get("failures", []):
        say(f"  FAILED  {entry.get('name') or entry.get('pkg')}: {clip(entry.get('detail'), width() - 24)}")
    say("")
    say(f"Session folder: {state.session.directory}")
    say("Undo files:     rollback.sh (Linux/macOS) and rollback.bat (Windows) in that folder")
    say("Undo from here: run this tool again with --undo latest")

    failed = int(counts.get("failed", 0) or 0) > 0
    if args.restart or (prompt.interactive and not args.no_restart
                        and prompt.yes("\nRestart the phone now (recommended)?", default=False)):
        say("")
        try:
            state.restart_summary = restart_phone(adb, state.session, scan, summary, CliJob("restart"))
            state.phase = "restarted"
        except (VerifyError, AdbError) as exc:
            err(f"Restart problem: {exc}")
    if args.report or args.optimize or (prompt.interactive and not args.no_report and state.phase == "restarted"
                       and prompt.yes("\nMeasure the phone and write the report now?", default=True)):
        make_report(state, adb, args)
        optimize_step(state, adb, args, prompt)
    else:
        say("\nTest calls, SMS, mobile data, Wi-Fi, camera, notifications, alarms, Play Store and banking apps.")
    return EXIT_FAILED_CHANGES if failed else EXIT_OK


def wait_for_exit(prompt: Prompter) -> None:
    """Keep the window open (it would close on its own when double-clicked on Windows)."""
    if not prompt.interactive or sys.stdout is None or not sys.stdout.isatty():
        return
    say("")
    while True:
        try:
            answer = input("Type exit to close: ").strip().lower()
        except (EOFError, KeyboardInterrupt):
            say("")
            return
        if answer == "exit":
            return


def make_report(state: AppState, adb: Adb, args) -> None:
    say("")
    try:
        report = collect_after(adb, state.session, state.scan, state.plan, state.apply_summary,
                               CliJob("report"), min_uptime=args.min_uptime,
                               restarted=state.phase == "restarted")
    except (VerifyError, AdbError) as exc:
        err(f"Report problem: {exc}")
        return
    state.report, state.phase = report, "reported"
    say("")
    say("Before / after")
    for row in report.get("rows", []):
        say(f"  {clip(row.get('measure'), 52):<52} {row.get('before')!s:>12} -> {row.get('after')!s:<12}")
    for note in report.get("warnings", []):
        say("Note: " + clip(note, width() - 6))
    say(f"\nFull report: {state.session.directory / 'report.md'}")


def optimize_step(state: AppState, adb: Adb, args, prompt: Prompter) -> None:
    """Optional last step, only after the report exists. Never runs unless asked for."""
    if state.phase != "reported" or args.no_optimize:
        return
    if not args.optimize:
        if not prompt.interactive or args.yes:
            return
        say("")
        say("Optional last step: let Android optimize apps now (5-20 minutes, phone may get warm).")
        if not prompt.yes("Optimize apps now?", default=False):
            return
    say("")
    try:
        summary = run_optimize(adb, state.session, state.scan, state.apply_summary, state.report, CliJob("optimize"))
    except (OptimizeError, AdbError) as exc:
        err(f"Optimize problem: {exc}")
        return
    state.optimize_summary = summary
    say("Optimization " + ("completed." if summary.get("ok") else "did not run: " + str(summary.get("detail"))))
    for row in summary.get("launch_times", []):
        say(f"  {clip(row['package'], 44):<44} {row['before_s']:.3f} s -> {row['after_s']:.3f} s")
    say(f"Added to: {state.session.directory / 'report.md'}")


def undo_flow(adb: Adb, target: str, yes: bool, prompt: Prompter) -> int:
    root = app_data_dir() / "sessions"
    if target == "latest":
        folders = sorted((p for p in root.glob("*") if (p / "undo_records.json").exists()), key=lambda p: p.name)
        if not folders:
            err(f"No session with undo records under {root}")
            return EXIT_USAGE
        folder = folders[-1]
    else:
        folder = Path(target).expanduser()
        if not (folder / "undo_records.json").exists():
            folder = root / target
    records_file = folder / "undo_records.json"
    if not records_file.exists():
        err(f"No undo_records.json in {folder}")
        return EXIT_USAGE
    import json
    session = Session(folder, json.loads(records_file.read_text(encoding="utf-8")))
    session.adb_path = adb.executable
    pending = [e for e in session.undo if not e.get("undone_at")]
    say(f"Session {folder.name}: {len(pending)} change(s) not yet undone, {len(session.undo)} recorded.")
    if not yes:
        if not prompt.interactive:
            err("Add --yes to undo without a prompt.")
            return EXIT_USAGE
        if not prompt.yes("Restore everything that can be restored?", default=False):
            say("Cancelled.")
            return EXIT_OK
    try:
        summary = undo_all(adb, session, CliJob("undo"))
    except (AdbError, RuntimeError) as exc:
        err(f"Undo stopped: {exc}")
        return EXIT_FAILED_CHANGES
    counts = summary["counts"]
    say(f"\nRestored {counts['restored']}, failed {counts['failed']}, could not be restored {counts['skipped']}.")
    for item in summary.get("skipped", []):
        say(f"  not restorable: {item.get('name')}  {clip(item.get('note'), width() - 30)}")
    return EXIT_FAILED_CHANGES if counts["failed"] else EXIT_OK


# --------------------------------------------------------------------------
# Entry point
# --------------------------------------------------------------------------

def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="debloater-headless",
        description=f"{APP_NAME} {__version__}: terminal-only mode (no browser needed).",
        epilog="Examples:\n"
               "  debloater-headless.sh                       guided, interactive\n"
               "  debloater-headless.sh --list                scan and print the review list only\n"
               "  debloater-headless.sh --preset minimal --yes\n"
               "  debloater-headless.sh --select A1,A2,A5 --yes --restart --report\n"
               "  debloater-headless.sh --undo latest",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    p.add_argument("--adb", default="", help="full path to adb (auto-detected when omitted)")
    p.add_argument("--serial", default="", help="phone serial when several are connected")
    p.add_argument("--list", action="store_true", help="scan and print the review list, change nothing")
    p.add_argument("--preset", choices=["minimal", "recommended"], help="apply a preset without the menu")
    p.add_argument("--select", default="", help="comma-separated item IDs to apply (from --list)")
    p.add_argument("--exclude", default="", help="comma-separated package names to leave out")
    p.add_argument("--policy", choices=["restrict", "leave"], default="restrict",
                   help="for apps that refuse to disable: restrict background use (default) or leave alone")
    p.add_argument("--animation-scale", type=float, default=None, metavar="0-2",
                   help="set window, transition and animator animation speed (1 = normal, 0.5 = twice as fast, "
                        "0 = off); adds the Animation speed change to the selection")
    p.add_argument("--su-for", default="",
                   help="comma-separated package names that may be disabled with su if the normal disable fails "
                        "(opt-in, preinstalled apps only; su is never used to uninstall)")
    p.add_argument("--yes", action="store_true", help="do not ask for confirmation (for scripts)")
    p.add_argument("--restart", action="store_true", help="restart the phone after applying")
    p.add_argument("--no-restart", action="store_true", help="never offer a restart")
    p.add_argument("--report", action="store_true", help="measure and write the before/after report after applying")
    p.add_argument("--no-report", action="store_true", help="never offer the report")
    p.add_argument("--optimize", action="store_true",
                   help="optional last step: after the report, run Android's app optimization (needs the report; 5-20 min)")
    p.add_argument("--no-optimize", action="store_true", help="never offer the optimize step")
    p.add_argument("--min-uptime", type=int, default=180, help="seconds the phone must be up before measuring (default 180)")
    p.add_argument("--undo", metavar="latest|FOLDER", help="undo the changes recorded in a session and exit")
    p.add_argument("--refresh-uad", action="store_true", help="re-download the UAD-ng list before scanning")
    p.add_argument("--demo", action="store_true", help="use a built-in sample phone (read-only, no ADB)")
    p.add_argument("--version", action="version", version=f"{APP_NAME} {__version__} (headless)")
    return p


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(errors="replace")
        except (AttributeError, ValueError):
            pass
    args = build_parser().parse_args(argv)
    prompt = Prompter(interactive=sys.stdin.isatty() and not args.yes)
    try:
        code = run(args, prompt)
    except SystemExit as exc:  # e.g. adb missing: still let the user read the message
        code = exc.code if isinstance(exc.code, int) else EXIT_USAGE
    # Every interactive run ends with a confirmation, so a window opened by
    # double-clicking does not close before the output can be read.
    if code != EXIT_INTERRUPTED:
        wait_for_exit(prompt)
    return code


def run(args, prompt: Prompter) -> int:
    say(f"{APP_NAME} {__version__} (headless)")
    try:
        state = AppState(demo=args.demo)
        if args.demo:
            say("Demo mode: sample phone, read-only. Nothing is sent to any phone.")
            do_scan(state, None, args)
            print_plan(state.plan)
            if not args.list:
                say("\nDemo mode is read-only, so nothing was applied.")
            return EXIT_OK

        adb = find_adb(args)
        state.set_adb(adb.executable)
        adb = choose_phone(adb, args, prompt)
        state.serial = adb.serial

        if args.undo:
            return undo_flow(adb, args.undo, args.yes, prompt)

        do_scan(state, adb, args)
        print_plan(state.plan)
        if state.scan.get("blocked"):
            err("\n" + state.scan["blocked"])
            return EXIT_BLOCKED
        if args.list:
            say(f"\nReview files saved in {state.session.directory}. No changes were made.")
            return EXIT_OK
        return apply_flow(state, adb, args, prompt)
    except ScanError as exc:
        err(f"Scan problem: {exc}")
        return EXIT_BLOCKED
    except AdbError as exc:
        err(f"ADB problem: {exc}")
        return EXIT_USAGE
    except KeyboardInterrupt:
        err("\nInterrupted. Anything already changed can be undone with --undo latest.")
        return EXIT_INTERRUPTED
    except BrokenPipeError:
        # Output piped into something like `head`; not an error.
        try:
            sys.stdout = None  # avoid a second error while Python flushes at exit
        except Exception:
            pass
        return EXIT_OK


if __name__ == "__main__":
    raise SystemExit(main())
