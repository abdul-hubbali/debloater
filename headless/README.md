# Debloater, headless (terminal-only) mode

The same engine as the browser app, driven from a terminal. No browser, no
display, no extra Python packages. It works over SSH and on servers with no GUI.

Requirements: Python 3.10+, `adb`, a phone with USB debugging on, plugged into the
machine you run this on.

```
sudo apt install adb          # Debian/Ubuntu     (Fedora: sudo dnf install android-tools)
```

## Start

| System | Command |
|---|---|
| Linux / macOS | `./headless/debloater-headless.sh` |
| Windows (Command Prompt or PowerShell) | `headless\debloater-headless.bat` |

With no options it is guided: it finds adb and the phone, scans, prints the review
list, and asks what to apply. Nothing changes until you answer `y` to the final "Apply these changes?" question.

```
What should be applied?
  1  Minimal      the safest, pre-selected items
  2  Recommended  minimal plus low-risk extras
  3  Pick group by group
  4  Type item IDs, e.g. A1,A2,R4
  q  Quit without changing anything
```

Every run in a terminal ends with `Type exit to close:` and waits for you to type
`exit`, so the output is not lost when a window closes by itself (for example when
the Windows launcher is double-clicked). This also applies to `--list`, `--undo`,
`--demo` and error messages. With `--yes` or when output is piped (scripts, cron),
it exits on its own. Ctrl+C exits immediately.

## Options

| Option | What it does |
|---|---|
| `--list` | Scan and print the review list. Changes nothing. |
| `--preset minimal\|recommended` | Choose a preset without the menu. |
| `--select A1,A2,R4` | Apply exactly these item IDs (IDs come from `--list`). |
| `--exclude pkg1,pkg2` | Leave these packages out of the selection. |
| `--yes` | Skip the confirmation (needed when there is no terminal, e.g. in scripts). |
| `--restart` / `--no-restart` | Restart the phone after applying, or never offer it. |
| `--report` / `--no-report` | Write the before/after report after a restart, or never offer it. |
| `--optimize` / `--no-optimize` | Optional last step after the report (`--optimize` implies `--report`): run Android's app optimization (5-20 min) and add launch-time results to `report.md`, or never offer it. Interactive mode asks after the report, default no. |
| `--policy restrict\|leave` | For apps that refuse to be disabled: limit background use (default) or leave alone. |
| `--su-for pkg1,pkg2` | Opt-in, rooted phones only: if the normal disable of these selected, preinstalled apps is refused, disable them with `su`. Never used to uninstall. In interactive mode you are asked which eligible apps may use su. |
| `--undo latest` | Undo the changes recorded in the newest session (or give a session folder). |
| `--serial SERIAL` | Pick a phone when several are connected. |
| `--adb PATH` | Full path to adb if it is not auto-detected. |
| `--refresh-uad` | Re-download the UAD-ng list first. |
| `--demo` | Sample phone, read-only. No adb needed. |

Examples:

```
./headless/debloater-headless.sh --list
./headless/debloater-headless.sh --preset minimal --yes --restart --report
./headless/debloater-headless.sh --select A1,A2,A5 --yes
./headless/debloater-headless.sh --undo latest
```

## Where things are saved

Every run has a session folder (printed at the end) under:

- Linux: `~/.local/share/debloater/sessions/`
- Windows: `%LOCALAPPDATA%\Debloater\sessions\`

It holds `review.md`, the removal log, `report.md` (if made), and the undo files
`rollback.sh` (Linux/macOS) and `rollback.bat` (Windows). The undo commands are
written **before** each change. Downloaded-type apps cannot be restored by undo;
the tool tells you which ones.

## Exit codes

`0` ok, `1` some changes failed, `2` usage or adb/phone problem, `3` blocked
(for example a work or school phone), `130` interrupted with Ctrl+C.
