"""Guards for the web UI: static files, the CSP, and the layered-phone figure."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import tempfile
import threading
import unittest
from pathlib import Path
from urllib.request import Request, urlopen

from debloater.app import DebloaterServer, Handler
from debloater.work import AppState

WEB = Path(__file__).resolve().parent.parent / "web"


class StaticAndCspTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        import os
        cls.previous_home = os.environ.get("DEBLOATER_HOME")
        os.environ["DEBLOATER_HOME"] = cls.tmp.name
        cls.server = DebloaterServer(("127.0.0.1", 0), Handler, AppState(demo=True), "t", False)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        import os
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=3)
        if cls.previous_home is None:
            os.environ.pop("DEBLOATER_HOME", None)
        else:
            os.environ["DEBLOATER_HOME"] = cls.previous_home
        cls.tmp.cleanup()

    def get(self, path):
        with urlopen(Request(f"http://127.0.0.1:{self.server.port}{path}"), timeout=10) as response:
            return response.status, response.headers.get("Content-Type", ""), response.read().decode("utf-8")

    def test_every_static_file_the_page_loads_is_served(self):
        _status, _type, html = self.get("/")
        sources = re.findall(r'(?:src|href)="(/static/[^"]+)"', html)
        self.assertIn("/static/figure.js", sources)
        self.assertGreaterEqual(len(sources), 4)
        for source in sources:
            status, content_type, body = self.get(source)
            self.assertEqual(status, 200, source)
            self.assertTrue(body.strip(), source)
            self.assertNotIn("text/html", content_type, source)

    def test_page_has_no_inline_styles_or_scripts_the_csp_would_block(self):
        html = (WEB / "index.html").read_text(encoding="utf-8")
        self.assertIsNone(re.search(r'\sstyle="', html), "inline style attributes are blocked by style-src 'self'")
        for match in re.finditer(r"<script\b([^>]*)>(.*?)</script>", html, re.S):
            self.assertIn("src=", match.group(1), "inline script would be blocked")
            self.assertFalse(match.group(2).strip())
        js = (WEB / "figure.js").read_text(encoding="utf-8")
        self.assertNotIn(".style.", js)
        self.assertNotIn('setAttribute("style"', js)

    def test_figure_host_and_caption_exist_in_the_page(self):
        html = (WEB / "index.html").read_text(encoding="utf-8")
        self.assertIn('data-figure="layers"', html)
        self.assertIn("data-figure-caption", html)
        self.assertIn('role="img"', html)

    def test_stylesheet_has_focus_ring_and_reduced_motion(self):
        css = (WEB / "style.css").read_text(encoding="utf-8")
        self.assertIn(":focus-visible", css)
        self.assertIn("prefers-reduced-motion", css)
        for token in ("--fg-hi", "--fg-edge", "--fg-mid", "--fg-lo", "--fg-plate"):
            self.assertIn(token, css)

    def test_liquid_glass_is_removed(self):
        for name in ("index.html", "style.css", "theme.js", "app.js"):
            text = (WEB / name).read_text(encoding="utf-8").lower()
            self.assertNotIn("glass", text, name)
            self.assertNotIn("backdrop-filter", text, name)


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class ThemeTests(unittest.TestCase):
    def test_detects_system_theme_until_user_picks_one(self):
        harness = r'''
        const fs = require("fs");
        const src = fs.readFileSync(%s, "utf8");
        function run(osDark, saved) {
          const store = {};
          if (saved !== null) store["debloater-theme"] = saved;
          let media = { matches: osDark, addEventListener(_, fn) { media.change = fn; } };
          const listeners = {};
          const btn = {
            attrs: {}, setAttribute(k, v) { this.attrs[k] = v; },
            getAttribute(k) { return this.attrs[k] || null; },
            addEventListener(ev, fn) { listeners[ev] = fn; }
          };
          const root = {
            attrs: {}, setAttribute(k, v) { this.attrs[k] = v; },
            getAttribute(k) { return this.attrs[k] || null; }
          };
          const win = { matchMedia: () => media };
          const ls = {
            getItem: k => (k in store ? store[k] : null),
            setItem: (k, v) => { store[k] = v; }
          };
          const doc = {
            documentElement: root, getElementById: id => (id === "themeBtn" ? btn : null),
            addEventListener(ev, fn) { listeners["doc:" + ev] = fn; }
          };
          function activate() {
            global.window = win;
            global.localStorage = ls;
            global.document = doc;
          }
          activate();
          new Function(src)();
          listeners["doc:DOMContentLoaded"]();
          return {
            theme: () => root.getAttribute("data-theme"),
            title: () => btn.getAttribute("title"),
            store, media, listeners, activate
          };
        }
        const light = run(false, null);
        const lightInitial = light.theme();
        const dark = run(true, null);
        const darkInitial = dark.theme();
        const saved = run(false, "dark");
        const savedInitial = saved.theme();
        dark.activate();
        dark.media.matches = false;
        dark.media.change();
        const darkAfterOsChange = dark.theme();
        saved.activate();
        saved.media.matches = true;
        saved.media.change();
        const savedAfterOsChange = saved.theme();
        light.activate();
        light.listeners["click"]();
        saved.activate();
        saved.listeners["click"]();
        console.log(JSON.stringify({
          lightInitial, darkInitial, darkAfterOsChange, savedInitial, savedAfterOsChange,
          savedAfterClick: saved.theme(),
          storedAfterClick: light.store["debloater-theme"],
          savedStoredAfterClick: saved.store["debloater-theme"],
          labelAfterClick: light.title()
        }));
        ''' % json.dumps(str(WEB / "theme.js"))
        out = subprocess.run(["node", "-e", harness], capture_output=True, text=True, timeout=20, check=True)
        result = json.loads(out.stdout)
        self.assertEqual(result["lightInitial"], "light")
        self.assertEqual(result["darkInitial"], "dark")
        self.assertEqual(result["darkAfterOsChange"], "light")
        self.assertEqual(result["savedInitial"], "dark")
        self.assertEqual(result["savedAfterOsChange"], "dark")
        self.assertEqual(result["savedAfterClick"], "light")
        self.assertEqual(result["storedAfterClick"], "dark")
        self.assertEqual(result["savedStoredAfterClick"], "light")
        self.assertEqual(result["labelAfterClick"], "Switch to light mode")


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class FigureGeometryTests(unittest.TestCase):
    def run_node(self, expression: str):
        script = f'const f = require({json.dumps(str(WEB / "figure.js"))}); console.log(JSON.stringify({expression}));'
        out = subprocess.run(["node", "-e", script], capture_output=True, text=True, timeout=20, check=True)
        return json.loads(out.stdout)

    def test_frame_has_four_layers_and_reviewed_layer_carries_the_marks(self):
        result = self.run_node("f.frame({gap: 20, lift: 40, sel: 1})")
        layers = result["layers"]
        self.assertEqual(len(layers), 4)
        self.assertEqual([bool(layer["strike"]) for layer in layers], [False, True, False, False])
        self.assertEqual([layer["plateRole"] for layer in layers], ["edge", "hi", "edge", "edge"])
        for layer in layers:
            self.assertTrue(layer["plate"].startswith("M") and layer["plate"].endswith("Z"))
        blob = json.dumps(result)
        self.assertNotIn("NaN", blob)
        self.assertNotIn("undefined", blob)

    def test_every_pose_stays_inside_the_viewbox(self):
        poses = [(g, l, s) for g in (8, 20, 32) for l in (34, 56) for s in range(4)]
        result = self.run_node("{poses: %s.map(p => f.frame({gap: p[0], lift: p[1], sel: p[2]})), view: f.VIEW}" % json.dumps(poses))
        view = result["view"]
        for frame in result["poses"]:
            paths = [frame["connectors"]] + [layer["plate"] for layer in frame["layers"]]
            for path in paths:
                for x, y in re.findall(r"(-?\d+\.?\d*),(-?\d+\.?\d*)", path):
                    self.assertTrue(0 <= float(x) <= view["w"], path)
                    self.assertTrue(0 <= float(y) <= view["h"], path)

    def test_captions_name_the_layer(self):
        self.assertEqual(self.run_node("f.caption(1)"), "preinstalled apps \u00b7 reviewed by you")
        self.assertEqual(self.run_node("f.caption(3)"), "screen")


if __name__ == "__main__":
    unittest.main()
