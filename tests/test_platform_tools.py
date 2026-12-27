import io
import tempfile
import unittest
import zipfile

from debloater.platform_tools import install, os_name


def opener(*names):
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as bundle:
        for name in names:
            bundle.writestr(name, "x")
    return lambda url, timeout: io.BytesIO(data.getvalue())


class PlatformToolsTests(unittest.TestCase):
    def test_installs_adb(self):
        exe = "adb.exe" if os_name() == "windows" else "adb"
        with tempfile.TemporaryDirectory() as root:
            self.assertTrue(install(opener(f"platform-tools/{exe}"), root).is_file())

    def test_replace_downloads_a_fresh_copy(self):
        exe = "adb.exe" if os_name() == "windows" else "adb"
        name = f"platform-tools/{exe}"
        with tempfile.TemporaryDirectory() as root:
            first = install(opener(name), root)
            first.write_text("old")
            self.assertEqual(install(opener(name), root).read_text(), "old")
            self.assertEqual(install(opener(name), root, replace=True).read_text(), "x")

    def test_rejects_path_escape(self):
        with tempfile.TemporaryDirectory() as root, self.assertRaises(ValueError):
            install(opener("platform-tools/../evil"), root)
