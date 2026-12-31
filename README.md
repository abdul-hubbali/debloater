# Debloater

A local browser GUI for safe Android debloating over ADB. It replaces the
AI-driven prompt with a fixed, review-first workflow that runs entirely on your
computer. There is no account, no cloud and no AI.

- **Windows and Linux** — plain Python 3.10+ and the official Android platform-tools.
- **No dependencies** — the backend uses only the Python standard library.
- **Read-only first** — it scans the phone, detects protected roles and builds a review list before changing anything.
- **You approve every change** — Group A is pre-selected, everyday apps are never pre-selected.
- **Undo is written first** — a restore command is saved before each change.
- **Measured report** — one restart, a short checklist and real before/after numbers.

> Debloating is never risk-free. Back up your data, keep the USB cable connected
> and review each app before removing it. Do not use this on a work or school
> phone.

## Requirements

- Python 3.10 or newer (3.12 recommended).
- Android platform-tools (`adb`) from Google:
  <https://developer.android.com/tools/releases/platform-tools>
- A USB data cable. A charge-only cable will not work.
- On the phone: Developer options → **USB debugging** on, USB mode set to
  **File transfer**, and **Allow** tapped on the debugging prompt.

No `pip install` step is needed.

## Start

### Windows

1. Install Python 3 from <https://www.python.org/downloads/> and tick
   **Add python.exe to PATH**.
2. Double-click **`start-windows.bat`**.
3. The browser opens at `http://127.0.0.1:8765/`.

If `adb` is not detected, open **Use a custom path** and point to
`C:\platform-tools\adb.exe`.

### Linux

```bash
chmod +x start-linux.sh
./start-linux.sh
```

If `adb` is missing:

```bash
sudo apt install adb        # Debian / Ubuntu
sudo dnf install android-tools   # Fedora
```

The launcher is just a shortcut for:

```bash
python3 -m debloater
```

### Demo mode (no phone)

Preview the review screen, safety labels and downloads with a read-only sample
phone:

```bash
python3 -m debloater --demo
```

Demo mode never starts ADB and applying changes is disabled. Start without
`--demo` to use a real phone.

### Options

```text
--port 8765        local web port
--host 127.0.0.1   bind address (keep the default for safety)
--adb PATH         full path to adb (auto-detected when omitted)
--demo             read-only sample phone
--no-browser       do not open the browser automatically
--version          print the version
```

## The workflow

1. **Connect** — Detect ADB, plug in the phone, unlock it and allow USB debugging.
   When one phone is connected it is selected automatically. Press **Use this
   phone** and the read-only scan starts right away.
2. **Scan** — Read-only. The tool records device identity, installed packages,
   protected roles, storage, RAM, battery and app state, then downloads the
   public UAD-ng list and builds a review plan.
3. **Review** — Apps are grouped by purpose and risk:
   - **Safe / Group A** — lock-screen stories, ad services, second app stores,
     partner preloads and other low-risk items.
   - **You may use this** — everyday apps such as Maps, Photos, YouTube, Gmail,
     camera, gallery, clock and calendar. Never pre-selected.
   - **Advanced / Expert** — rarely used features. Expert apps are only
     disabled, never uninstalled.
   - **Unsafe** — never offered.
   - **Manual** — settings you should change yourself.
4. **Apply** — Every restore command is written before the matching change.
   Uninstall is used where it is reversible with `cmd package install-existing`.
   If the phone refuses, the tool restricts background activity or leaves the
   app alone, depending on your choice. On Android 7 and older it disables
   instead of removing.
   **Optional: disable with su (rooted phones).** Some phones, mostly vivo, OPPO and
   other OEM app stores and Google apps such as YouTube, refuse a normal ADB
   disable. For preinstalled apps that can be disabled or removed, each row in the
   review list has an unticked box, **If disabling fails, try with su**. It is
   per app, off by default, and only active while the app itself is selected.
   - su is tried only after the normal disable has been refused, and only for the
     apps you ticked. Without root, or if you deny the root prompt on the phone,
     the usual fallback (mute a store, restrict background activity) still applies.
   - su is only ever used to **disable** an app. It is never used to uninstall, hide
     or change anything else.
   - Its undo command is saved first and also runs through su, in the app, in
     `rollback.sh` and in `rollback.bat`.
   - Headless: `--su-for com.vivo.appstore,com.google.android.youtube`.
5. **Restart & test** — One restart. The tool waits for the phone to boot, retries
   any disabled app that came back, and gives you a checklist for calls, SMS,
   data, camera, notifications and banking apps.
6. **Report** — After at least three minutes of uptime, it measures storage,
   RAM, app counts and re-checks the changes. Session files are downloadable.
7. **Optimize apps (optional, last step)** — Shown at the bottom of the Report
   page once the report exists. It runs Android's own `bg-dexopt-job` (5–20
   minutes, the phone may get warm), compares the launch time of a couple of apps
   before and after, and appends the result to `report.md`. It is not part of the
   review list, never runs unless you press the button, needs Android 7+, changes
   nothing that needs undoing and can run once per round. Headless: `--optimize`.

## What is protected

**Animation speed (optional).** The Report step ends with an *Animation speed* card: a slider
from 0 (off) to 2×, with Off / 0.5× / 1× shortcuts. Apply sets `window_animation_scale`,
`transition_animation_scale` and `animator_duration_scale` together. The previous values
(or "unset") are saved to the undo file first, so *Undo all changes* restores them.

**Look and feel.** The interface uses one stroke weight (a CSS pixel), a neutral ink-on-plate
palette and monospace captions for numbers and labels, so colour is kept for meaning:
green safe, amber use, red data. The Connect screen shows a line drawing of a cluttered phone beside a
tidy one; it holds still with *reduce motion*. On first launch the theme follows your system's light or
dark setting; the top-bar button lets you switch and remembers your choice.

Apart from the optional per-app su fallback above, the tool does not use root.

The tool never offers the home screen, keyboard, dialer, SMS app, browser,
assistant, accessibility services, WebView, camera, gallery, Play Store, Google
Play services, device admins or system updaters. Roles and the WebView package
are detected from the phone itself, so replacing the default launcher or
keyboard does not remove the new one.

A phone with a device owner (work/school management) is blocked with an
explanation.

## Undo

The **Apply** tab has **Undo all changes now**. It runs the saved commands in
reverse order. The **Restart & test** page also has a **Download rollback.bat**
button and recommends saving that file before you close the tool — it is the
copy you can keep for later if something breaks.

Session files also include:

| File | Purpose |
|---|---|
| `rollback.bat` | Double-click on Windows to restore. |
| `rollback.sh` | `sh rollback.sh` on Linux/macOS. |
| `removal_log.csv` | One line per change with the result. |
| `review.md` | The review list as a Markdown table. |
| `report.md` | Before/after measurements, notes and every change. |
| `scan.json`, `plan.json` | Raw scan and review plan. |
| raw `.txt` files | The ADB output used for the scan. |

Downloaded-type apps (installed from the Play Store) are marked **Deletes its
data**. There is no `install-existing` source for them, so only the Play Store
can bring them back. The tool does not pretend otherwise.

## Data folder

Sessions, settings and the UAD-ng cache stay on your computer:

- Windows: `%LOCALAPPDATA%\Debloater`
- Linux: `~/.local/share/debloater`

Set `DEBLOATER_HOME` to use a different folder. Nothing is uploaded. The only
network request is the public UAD-ng list from GitHub, with a built-in fallback
when it is unavailable. Pressing **Updates** also checks GitHub Releases for a newer version. **Install ADB for me** downloads platform-tools from Google, only after you tick the consent box.

## Troubleshooting

**adb is not detected.** Install platform-tools, then use **Use a custom path**.
Linux usually needs `sudo apt install adb`.

**Use this phone does nothing.** Check the version badge in the top bar; it
should read `v1.0.3` or newer. If it does not, pull the latest `deboater` branch
and restart the terminal running Debloater, then reload the page. If you have two
phones or a wireless-debugging entry in the list, click the radio button next to
the right phone first. Any error is shown in the red banner and under the device
list.

**The phone appears as `unauthorized`.** Unlock it, tap **Allow** on the USB
debugging prompt, then detect again.

**`device offline` or it disconnects mid-run.** Try another USB cable/port,
keep the phone unlocked, and disable USB power saving. Reconnect and scan again.

**No apps are offered.** Check the warnings at the top of the review screen. A
fresh phone may already be clean, the UAD-ng list may be missing, or a staying
app may depend on the candidates.

**A banking app refuses to open.** Some apps block phones with Developer
options on. When you are finished, turn off USB debugging and Developer
options.

**Something broke.** Use **Undo all changes now** or run `rollback.bat` /
`sh rollback.sh`, then restart the phone. A factory reset is the last resort.

## Development

Run the tests (no phone or network needed):

```bash
python3 -m unittest discover -s tests -t .
```

The suite uses a stateful fake `adb` and covers parsing, plan safety rules, the
full scan → apply → report → undo flow, the HTTP API and demo mode.

Build a single-file executable with PyInstaller:

```bash
python3 -m pip install pyinstaller
# Linux/macOS
pyinstaller --noconfirm --onefile --name Debloater --add-data "web:web" run.py
# Windows
pyinstaller --noconfirm --onefile --name Debloater --add-data "web;web" run.py
```

A ready-to-use GitHub Actions workflow is saved at `scripts/github-workflows/build.yml`. Copy it to `.github/workflows/build.yml` in your fork to build Linux and Windows artifacts on every push. It is kept outside `.github/` here so the project can be pushed with a token that does not have the GitHub `workflow` scope.

## Project layout

```text
debloater/        Python backend and workflow
  app.py          local HTTP server, token guard, static files
  adb.py          ADB discovery and list-based command execution
  scan.py         read-only phone scan
  catalog.py      safety rules, grouping, UAD-ng classification
  apply.py        rollback-first changes and refusal ladder
  su.py           optional su helper: can only disable/re-enable a package
  animations.py   optional animation speed (window/transition/animator scale)
  finish.py       restart, verification, after measurements, report
  optimize.py     optional last step: bg-dexopt-job and launch-time comparison
  undo.py         reverse-order restore
  work.py         sessions, jobs, rollback files, CSV log
  demo.py         read-only sample phone
web/              vanilla HTML/CSS/JS front end
tests/            fake adb and test suite
scripts/          packaging helpers
```

The server binds to `127.0.0.1` only, requires a per-run token for every API
call, and checks the Host header. Keep those defaults unless you understand the
risk of exposing ADB control to your network.

## Headless mode (no browser)

On a server or any machine without a GUI, use the terminal version in the `headless/` folder. See [`headless/README.md`](headless/README.md).

## Updating

Press **Updates**, then **Download and install**, and restart Debloater. Git copies and packaged builds are updated by hand.

## Themes

Only the default theme ships with the app. **Style → Additional themes** downloads others from [Theme_Park](https://github.com/abdul-hubbali/Theme_Park).
