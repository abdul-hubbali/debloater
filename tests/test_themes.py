import io
import json
import tempfile
import unittest

from debloater import themes


def opener(css):
    files = {"index.json": json.dumps({"themes": [{"id": "demo", "name": "Demo", "files": ["theme.json", "theme.css"]}]}),
             "demo/theme.json": json.dumps({"name": "Demo", "button": "OK", "disclaimer": ["Hi"]}),
             "demo/theme.css": css}
    return lambda url, timeout: io.BytesIO(files[url[len(themes.BASE):]].encode())


class ThemeTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = temp.name

    def test_install_and_remove(self):
        themes.install("demo", opener("body { color: red; }"), self.root)
        self.assertIn("color: red", themes.stylesheet(self.root))
        themes.remove("demo", self.root)
        self.assertEqual(themes.installed(self.root), [])

    def test_outside_links_are_refused(self):
        with self.assertRaises(ValueError):
            themes.install("demo", opener("a { background: url(https://x.test/a.png) }"), self.root)
        self.assertEqual(themes.installed(self.root), [])

    def test_unknown_theme_is_refused(self):
        with self.assertRaises(ValueError):
            themes.install("../x", opener(""), self.root)
