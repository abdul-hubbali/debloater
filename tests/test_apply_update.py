import io
import tempfile
import unittest
import zipfile
from pathlib import Path

from debloater.update import apply_update


def opener(version):
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as bundle:
        bundle.writestr("debloater-x/debloater/__init__.py", f'__version__ = "{version}"\n')
        bundle.writestr("debloater-x/web/index.html", "new")

    def open_url(request, timeout):
        if hasattr(request, "full_url"):  # the release lookup
            return io.BytesIO(b'{"tag_name":"v9.0.0"}')
        return io.BytesIO(data.getvalue())
    return open_url


class ApplyUpdateTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        (self.root / "web").mkdir()
        (self.root / "web" / "index.html").write_text("old")

    def test_replaces_files(self):
        self.assertEqual(apply_update(opener("9.0.0"), self.root, "1.0.0"), "9.0.0")
        self.assertEqual((self.root / "web" / "index.html").read_text(), "new")

    def test_wrong_version_changes_nothing(self):
        with self.assertRaises(ValueError):
            apply_update(opener("8.0.0"), self.root, "1.0.0")
        self.assertEqual((self.root / "web" / "index.html").read_text(), "old")

    def test_git_copy_is_left_alone(self):
        (self.root / ".git").mkdir()
        with self.assertRaises(ValueError):
            apply_update(opener("9.0.0"), self.root, "1.0.0")
