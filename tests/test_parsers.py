"""Pure parsing tests. No device and no network are needed."""

from __future__ import annotations

import unittest

from debloater.parsers import (
    first_sentence,
    parse_appops_mode,
    parse_battery,
    parse_component_package,
    parse_device_policy,
    parse_df,
    parse_diskstats,
    parse_input_method,
    parse_meminfo,
    parse_package_list,
    parse_role_holders,
    parse_uptime,
    parse_webview,
    uad_name,
)


class PackageListTests(unittest.TestCase):
    def test_plain_and_verbose_lists(self):
        text = "package:com.example.one\npackage:com.example.two\n"
        self.assertEqual(parse_package_list(text), {"com.example.one": "", "com.example.two": ""})

    def test_verbose_list_keeps_paths(self):
        text = "package:/system/app/YouTube/YouTube.apk=com.google.android.youtube\n"
        self.assertEqual(
            parse_package_list(text),
            {"com.google.android.youtube": "/system/app/YouTube/YouTube.apk"},
        )


class MeasurementTests(unittest.TestCase):
    def test_df_toybox(self):
        text = (
            "Filesystem 1K-blocks Used Available Use% Mounted on\n"
            "/dev/block/dm-0 100000000 50000000 50000000 50% /data\n"
        )
        values = parse_df(text)
        self.assertAlmostEqual(values["used_mb"], 50000000 / 1024, places=1)
        self.assertAlmostEqual(values["free_mb"], 50000000 / 1024, places=1)

    def test_df_does_not_invent_values(self):
        self.assertEqual(parse_df(""), {"used_mb": None, "free_mb": None, "total_mb": None})

    def test_meminfo(self):
        text = (
            "Total RAM: 8,000,000K (status normal)\n"
            " Free RAM: 2,000,000K\n"
            " Used RAM: 6,000,000K\n"
            "Total PSS by process:\n"
            "    120,000K: com.facebook.katana (pid 123)\n"
            "     50,000K: com.android.chrome (pid 456)\n"
            "\n"
        )
        values = parse_meminfo(text)
        self.assertAlmostEqual(values["total_mb"], 8000000 / 1024, places=1)
        self.assertAlmostEqual(values["pss_mb"]["com.facebook.katana"], 120000 / 1024, places=1)

    def test_diskstats(self):
        text = (
            'Package Names: ["com.example.one", "com.example.two"]\n'
            "App Sizes: [1048576, 2097152]\n"
            "App Data Sizes: [1048576, 0]\n"
            "Cache Sizes: [0, 1048576]\n"
        )
        values = parse_diskstats(text)
        self.assertAlmostEqual(values["com.example.one"]["total"], 2.0, places=2)
        self.assertAlmostEqual(values["com.example.two"]["total"], 3.0, places=2)

    def test_uptime_and_battery(self):
        self.assertEqual(parse_uptime("1234.56 78.00"), 1234.56)
        self.assertEqual(parse_battery("level: 77\ntemperature: 310\n"), {"level": 77, "temperature": 310})

    def test_appops_modes(self):
        self.assertEqual(parse_appops_mode("RUN_ANY_IN_BACKGROUND: ignore", "RUN_ANY_IN_BACKGROUND"), "ignore")
        self.assertEqual(parse_appops_mode("mode=allow", "RUN_IN_BACKGROUND"), "allow")
        self.assertIsNone(parse_appops_mode("", "RUN_IN_BACKGROUND"))


class ComponentTests(unittest.TestCase):
    def test_roles_and_components(self):
        self.assertEqual(
            parse_role_holders("com.google.android.dialer/.DialerActivity"),
            ["com.google.android.dialer"],
        )
        self.assertEqual(
            parse_input_method("com.google.android.inputmethod.latin/com.android.inputmethod.latin.LatinIME"),
            ["com.google.android.inputmethod.latin"],
        )
        self.assertEqual(
            parse_component_package("priority=0\ncom.android.launcher3/.Launcher"),
            ["com.android.launcher3"],
        )

    def test_webview(self):
        text = "Current WebView package (name, version): (com.google.android.webview, 120.0)"
        self.assertEqual(parse_webview(text), ["com.google.android.webview"])

    def test_device_policy(self):
        self.assertFalse(parse_device_policy("Device Owner: none")["managed"])
        policy = parse_device_policy("Device Owner: ComponentInfo{com.example.mdm/.Admin}")
        self.assertTrue(policy["managed"])
        self.assertEqual(policy["owners"], ["com.example.mdm"])


class TextTests(unittest.TestCase):
    def test_uad_name(self):
        self.assertEqual(uad_name("com.example.app", "Example App\nDoes things."), "Example App")
        self.assertEqual(uad_name("com.example.my_app", ""), "My App")

    def test_first_sentence(self):
        self.assertEqual(first_sentence("First sentence. Second one."), "First sentence.")


if __name__ == "__main__":
    unittest.main()
