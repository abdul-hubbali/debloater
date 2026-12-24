"""Review-plan safety rules: what is offered and what is never offered."""

from __future__ import annotations

import unittest

from debloater.catalog import build_plan, items_by_id, selection_ids
from debloater.work import Session

from .factory import core_uad, make_scan, plan_fixture


def offered_packages(plan: dict) -> dict[str, dict]:
    return {item["pkg"]: item for item in items_by_id(plan).values() if item.get("pkg")}


class PlanTests(unittest.TestCase):
    def setUp(self):
        self.scan, self.catalog, self.plan = plan_fixture()

    def test_protected_packages_are_never_offered(self):
        offered = offered_packages(self.plan)
        for package in (
            "com.android.launcher3",
            "com.google.android.dialer",
            "com.google.android.apps.messaging",
            "com.android.chrome",
            "com.google.android.inputmethod.latin",
            "com.google.android.webview",
            "com.android.vending",
            "com.google.android.gms",
            "com.android.settings",
        ):
            self.assertNotIn(package, offered, package)

    def test_unsafe_and_unknown_are_never_offered(self):
        offered = offered_packages(self.plan)
        self.assertNotIn("com.example.unsafe", offered)
        self.assertNotIn("com.unknown.package", offered)

    def test_galaxy_store_disabled_without_samsung_pay(self):
        offered = offered_packages(self.plan)
        self.assertEqual(offered["com.sec.android.app.samsungapps"]["action"], "disable")

    def test_galaxy_store_muted_with_samsung_pay(self):
        from debloater.catalog import build_plan
        packages = list(core_uad()) + ["com.example.keep", "com.samsung.android.spay"]
        scan = make_scan(packages)
        plan = build_plan(scan, core_uad(), {"count": len(core_uad()), "source": "test"})
        offered = offered_packages(plan)
        self.assertEqual(offered["com.sec.android.app.samsungapps"]["action"], "mute")

    def test_other_stores_are_disabled(self):
        from debloater.catalog import build_plan
        stores = ["com.heytap.market", "com.oppo.market", "com.vivo.appstore",
                  "com.bbk.appstore", "com.transsnet.store"]
        uad = dict(core_uad())
        for name in stores:
            uad[name] = {"description": "An app store.", "list": "Oem", "removal": "Recommended",
                         "dependencies": [], "neededBy": [], "labels": []}
        scan = make_scan(list(uad) + ["com.example.keep"])
        plan = build_plan(scan, uad, {"count": len(uad), "source": "test"})
        offered = offered_packages(plan)
        for name in stores:
            self.assertEqual(offered[name]["action"], "disable", name)

    def test_group_a_feed_and_stores(self):
        offered = offered_packages(self.plan)
        self.assertEqual(offered["com.samsung.android.dynamiclock"]["level"], 1)
        self.assertEqual(offered["com.samsung.android.dynamiclock"]["action"], "uninstall")
        self.assertEqual(offered["com.sec.android.app.samsungapps"]["level"], 1)
        self.assertEqual(offered["com.sec.android.app.samsungapps"]["action"], "disable")  # no Samsung Pay in fixture
        self.assertIn("Galaxy Store", offered["com.sec.android.app.samsungapps"]["name"])

    def test_everyday_apps_are_opt_in(self):
        offered = offered_packages(self.plan)
        for package in ("com.netflix.mediaclient", "com.example.notes", "com.google.android.apps.photos", "com.google.android.youtube"):
            self.assertEqual(offered[package]["level"], 0, package)
            self.assertEqual(offered[package]["risk"], "use", package)
            self.assertIn(offered[package]["group"], {"Apps you may use", "Rarely used apps"})
        self.assertTrue(offered["com.netflix.mediaclient"]["downloaded"])

    def test_expert_is_disable_only(self):
        offered = offered_packages(self.plan)
        self.assertEqual(offered["com.example.expert"]["action"], "disable")
        self.assertEqual(offered["com.example.expert"]["group"], "Expert (disable only)")

    def test_dependency_of_staying_app_is_withheld(self):
        self.assertNotIn("com.example.shared", offered_packages(self.plan))
        self.assertTrue(any("com.example.shared" in warning or "Shared library" in warning for warning in self.plan["warnings"]))

    def test_settings_offered_but_optimize_is_not_a_review_item(self):
        items = items_by_id(self.plan)
        self.assertTrue(any(item["kind"] == "setting" for item in items.values()))
        self.assertFalse(any(item["kind"] == "optimize" for item in items.values()))
        self.assertNotIn("optimize", [section["key"] for section in self.plan["sections"]])

    def test_manual_tips_exist(self):
        manual = [item for item in items_by_id(self.plan).values() if item["kind"] == "manual"]
        self.assertTrue(manual)
        self.assertTrue(any("Developer options" in item["path"] for item in manual))

    def test_selection_ids_excludes_manual(self):
        ids = selection_ids(self.plan)
        by_id = items_by_id(self.plan)
        self.assertTrue(ids)
        self.assertFalse(any(by_id[item_id]["kind"] == "manual" for item_id in ids))

    def test_facebook_and_meta_apps_are_removed(self):
        packages = ["com.facebook.katana", "com.facebook.services", "com.facebook.orca",
                    "com.meta.example", "com.instagram.android", "com.example.keep"]
        scan = make_scan(packages, downloaded=["com.facebook.orca"])
        plan = build_plan(scan, core_uad(), {"count": len(core_uad()), "source": "test"})
        offered = offered_packages(plan)
        for name in ("com.facebook.katana", "com.facebook.services", "com.meta.example", "com.facebook.orca"):
            self.assertEqual(offered[name]["action"], "uninstall", name)
            self.assertEqual(offered[name]["group"], "Facebook and Meta", name)
        # preloaded copies are pre-selected; one the owner installed is not
        self.assertEqual(offered["com.facebook.katana"]["level"], 1)
        self.assertEqual(offered["com.meta.example"]["level"], 1)
        self.assertEqual(offered["com.facebook.orca"]["level"], 0)
        # other partner apps keep their old handling
        self.assertEqual(offered["com.instagram.android"]["action"], "uninstall")

    def test_owner_removal_list_and_oplus_stores(self):
        packages = ["com.oplus.tips", "wool.match.color.sort.jam.puzzle",
                    "com.oplus.themestore", "com.heytap.market", "com.example.keep"]
        scan = make_scan(packages, downloaded=[])
        plan = build_plan(scan, core_uad(), {"count": len(core_uad()), "source": "test"})
        offered = offered_packages(plan)
        for name in ("com.oplus.tips", "wool.match.color.sort.jam.puzzle"):
            self.assertEqual(offered[name]["action"], "uninstall", name)
            self.assertEqual(offered[name]["level"], 1, name)
        for name in ("com.oplus.themestore", "com.heytap.market"):
            self.assertEqual(offered[name]["action"], "disable", name)
            self.assertEqual(offered[name]["group"], "App stores", name)
        self.assertNotIn("com.example.keep", offered)

    def test_google_safetycore_and_contactkeys_are_removed(self):
        packages = ["com.google.android.safetycore", "com.google.android.contactkeys", "com.example.keep"]
        uad = dict(core_uad())
        uad["com.google.android.contactkeys"] = {"description": "Key Verifier for Messages", "removal": "Expert",
                                                  "list": "Google", "neededBy": [], "dependencies": [], "labels": []}
        plan = build_plan(make_scan(packages, downloaded=[]), uad, {"count": len(uad), "source": "test"})
        offered = offered_packages(plan)
        for name in packages[:2]:
            self.assertEqual(offered[name]["action"], "uninstall", name)
            self.assertEqual(offered[name]["group"], "Your removal list", name)
            self.assertEqual(offered[name]["level"], 1, name)
        self.assertNotIn("com.example.keep", offered)

    def test_google_safetycore_and_contactkeys_are_removed(self):
        packages = ["com.google.android.safetycore", "com.google.android.contactkeys"]
        uad = dict(core_uad())
        uad["com.google.android.contactkeys"] = {"description": "Key Verifier", "removal": "Expert",
                                                 "list": "Google", "neededBy": [], "dependencies": [], "labels": []}
        plan = build_plan(make_scan(packages, downloaded=[]), uad, {"count": len(uad), "source": "test"})
        offered = offered_packages(plan)
        for name in packages:
            self.assertEqual(offered[name]["action"], "uninstall", name)
            self.assertEqual(offered[name]["group"], "Your removal list", name)
            self.assertEqual(offered[name]["level"], 1, name)

    def test_translate_and_fitbit_prefix_are_removed(self):
        packages = ["com.coloros.translate", "com.fitbit.FitbitMobile", "com.fitbit.other", "com.example.keep"]
        scan = make_scan(packages, downloaded=["com.fitbit.FitbitMobile"])
        plan = build_plan(scan, core_uad(), {"count": len(core_uad()), "source": "test"})
        offered = offered_packages(plan)
        for name in packages[:3]:
            self.assertEqual(offered[name]["action"], "uninstall", name)
            self.assertEqual(offered[name]["group"], "Your removal list", name)
            self.assertEqual(offered[name]["level"], 1, name)
        self.assertNotIn("com.example.keep", offered)

    def test_levels_are_assigned(self):
        items = list(items_by_id(self.plan).values())
        self.assertTrue(any(item.get("level") == 1 for item in items))
        self.assertTrue(any(item.get("level") == 2 for item in items))
        self.assertTrue(any(item.get("level") == 0 for item in items))
        level_one = [item for item in items if item.get("level") == 1]
        self.assertTrue(all(item["risk"] == "safe" for item in level_one))

    def test_managed_phone_gets_blocked_warning(self):
        scan = make_scan(["com.facebook.katana"], downloaded=[])
        scan["management"] = {"managed": True, "owners": ["com.example.mdm"], "admins": []}
        scan["blocked"] = "This phone is managed."
        plan = build_plan(scan, core_uad(), {"count": len(core_uad()), "source": "test"})
        self.assertTrue(plan["blocked"])

    def test_no_uad_warns_and_still_offers_feed_rules(self):
        scan = make_scan(["com.samsung.android.dynamiclock", "com.unknown.package"], downloaded=[])
        plan = build_plan(scan, {}, {"count": 0, "source": "none"})
        self.assertTrue(any("UAD-ng list could not be loaded" in warning for warning in plan["warnings"]))
        self.assertIn("com.samsung.android.dynamiclock", offered_packages(plan))

    def test_rollback_bootstrap_is_plain_utf8(self):
        session = Session.create()
        try:
            session.append_undo({
                "package": "com.example.one",
                "name": "Example",
                "action": "uninstall",
                "restorable": True,
                "undo_shell": ["cmd package install-existing --user 0 com.example.one"],
            })
            bat = (session.directory / "rollback.bat").read_bytes()
            sh = (session.directory / "rollback.sh").read_bytes()
            self.assertFalse(bat.startswith(b"\xef\xbb\xbf"))
            self.assertFalse(sh.startswith(b"\xef\xbb\xbf"))
            self.assertIn(b"\r\n", bat)
            self.assertNotIn(b"\r\n", sh)
            self.assertIn(b"install-existing", sh)
        finally:
            import shutil
            shutil.rmtree(session.directory, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
