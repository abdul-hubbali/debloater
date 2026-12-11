"""Command-line entry point: python -m debloater."""

from __future__ import annotations

import argparse
import sys

from . import APP_NAME, __version__
from .adb import Adb, AdbError
from .app import serve
from .utils import app_data_dir
from .work import AppState


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="debloater",
        description=f"{APP_NAME}: a local browser GUI for safe Android debloating over ADB.",
    )
    parser.add_argument("--port", type=int, default=8765, help="local web port (default: 8765)")
    parser.add_argument("--host", default="127.0.0.1", help="bind address (keep the default for safety)")
    parser.add_argument("--adb", default="", help="full path to adb (auto-detected when omitted)")
    parser.add_argument("--demo", action="store_true", help="open a sample phone in read-only demo mode")
    parser.add_argument("--no-browser", action="store_true", help="do not open the browser automatically")
    parser.add_argument("--version", action="version", version=f"{APP_NAME} {__version__}")
    args = parser.parse_args(argv)

    print(f"{APP_NAME} {__version__}")
    print(f"Data folder: {app_data_dir()}")
    state = AppState(demo=args.demo)
    if args.demo:
        print("Demo mode: a sample phone is shown read-only. No ADB is used.")
    if args.adb:
        if args.demo:
            print("--adb is ignored in demo mode.", file=sys.stderr)
        else:
            adb = Adb.discover(args.adb)
            if not adb:
                print(f"adb was not found at: {args.adb}", file=sys.stderr)
                return 2
            try:
                adb.version()
            except AdbError as exc:
                print(str(exc), file=sys.stderr)
                return 2
            state.set_adb(adb.executable)
    serve(state=state, host=args.host, port=args.port,
          open_browser=not args.no_browser, demo=args.demo)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
