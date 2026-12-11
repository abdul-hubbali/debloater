"""PyInstaller entry point.

The package uses relative imports, so a tiny top-level script is the cleanest
target for ``pyinstaller run.py``.
"""

from debloater.__main__ import main

if __name__ == "__main__":
    raise SystemExit(main())
