"""Tests for bin/distctl. Stdlib only, temp dirs, no network."""
import importlib.machinery
import importlib.util
import io
import json
import os
import tempfile
import types
import unittest
from contextlib import redirect_stdout
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
_loader = importlib.machinery.SourceFileLoader("distctl", str(ROOT / "bin" / "distctl"))
_spec = importlib.util.spec_from_loader("distctl", _loader)
distctl = importlib.util.module_from_spec(_spec)
_loader.exec_module(distctl)


def app(**kw):
    base = {k: None for k in distctl.FIELDS}
    base.update(slug="demo", name="Demo", folder="Demo")
    base.update(kw)
    return base


class RegistryTest(unittest.TestCase):
    def test_repo_registry_is_valid(self):
        apps = distctl.load_registry(ROOT / "apps.json")
        self.assertEqual(distctl.check_registry(apps), [])

    def test_duplicates_and_bundle_pattern(self):
        apps = [app(bundle_id="com.ol1n.demo"), app(bundle_id="com.ol1n.Demo"),
                app(slug="old", name="Old", bundle_id="com.ab.old")]
        errs = "\n".join(distctl.check_registry(apps))
        self.assertIn("duplicitní slug", errs)
        self.assertIn("duplicitní bundle_id", errs)
        self.assertIn("mimo com.ol1n", errs)

    def test_legacy_bundle_allowed(self):
        self.assertEqual(distctl.check_registry([app(bundle_id="com.ab.old", legacy=True)]), [])

    def test_kids_cannot_measure(self):
        errs = distctl.check_registry([app(profile="kids", telemetry=True)])
        self.assertTrue(any("nesmí měřit" in e for e in errs))

    def test_missing_field_and_unknown_field(self):
        a = app(); del a["langs"]; a["team_id"] = "x"
        errs = "\n".join(distctl.check_registry([a]))
        self.assertIn("chybí pole 'langs'", errs)
        self.assertIn("neznámé pole 'team_id'", errs)

    def test_firebase_alias_not_id(self):
        errs = distctl.check_registry([app(firebase_project="app-distribution-xyz")])
        self.assertTrue(any("alias" in e for e in errs))

    def test_find_app_by_name(self):
        self.assertEqual(distctl.find_app([app()], "DEMO")["slug"], "demo")
        with self.assertRaises(distctl.Fail):
            distctl.find_app([app()], "nope")


class IapTest(unittest.TestCase):
    def test_prices_derived_from_tier(self):
        plan = distctl.iap_plan(app(), {"products": [
            {"id": "cars", "tier": "pack"}, {"id": "dinos", "tier": "pack"},
            {"id": "all", "tier": "all"}]})
        by = {p["product_id"]: p["price_usd"] for p in plan}
        self.assertEqual(by["com.ol1n.demo.pack.cars"], "0.99")
        self.assertEqual(by["com.ol1n.demo.all"], "4.99")
        self.assertEqual(by["com.ol1n.demo.all_s1"], "3.99")
        self.assertEqual(by["com.ol1n.demo.all_s4"], "0.99")

    def test_explicit_price_is_error(self):
        with self.assertRaises(distctl.Fail):
            distctl.iap_plan(app(), {"products": [{"id": "x", "tier": "pack", "price": "1.49"}]})

    def test_small_bundle_is_error(self):
        with self.assertRaises(distctl.Fail):
            distctl.iap_plan(app(), {"products": [{"id": "b", "tier": "bundle", "packs": ["a", "b"]}]})

    def test_unknown_tier(self):
        with self.assertRaises(distctl.Fail):
            distctl.iap_plan(app(), {"products": [{"id": "x", "tier": "gold"}]})


class DoctorTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        os.environ["DEV_ROOT"] = self.tmp.name
        os.environ["DISTCTL_ALLOW_SECRET_LIST"] = "0"  # no gh calls in tests
        self.repo = Path(self.tmp.name) / "Demo"
        (self.repo / ".github/workflows").mkdir(parents=True)
        (self.repo / "docs").mkdir()
        (self.repo / "lib").mkdir()

    def tearDown(self):
        self.tmp.cleanup()
        os.environ.pop("DEV_ROOT", None)

    def levels(self, a):
        return {c: lvl for lvl, c, _ in distctl.doctor_checks(a)}

    def test_missing_everything(self):
        lv = self.levels(app())
        self.assertEqual(lv["release-ios.yml"], "error")
        self.assertEqual(lv["docs/privacy.html"], "error")
        self.assertEqual(lv["secrets"], "skip")

    def test_good_app(self):
        (self.repo / ".github/workflows/release-ios.yml").write_text("x")
        (self.repo / ".github/workflows/release-android.yml").write_text(
            "groups: alfa\n  track: production\n")
        (self.repo / "docs/privacy.html").write_text("x")
        (self.repo / "docs/support.html").write_text("x")
        (self.repo / "lib/shop.dart").write_text("const price = '\\$0.99'; // all 4.99\n")
        lv = self.levels(app())
        for k in ("release-ios.yml", "docs/privacy.html", "firebase skupina", "play track", "ceny"):
            self.assertEqual(lv[k], "ok", k)

    def test_wrong_track_group_price(self):
        (self.repo / ".github/workflows/release-android.yml").write_text(
            "groups: testers\n  track: internal\n")
        (self.repo / "lib/shop.dart").write_text("final price = 1.49;\n")
        lv = self.levels(app())
        self.assertEqual(lv["firebase skupina"], "error")
        self.assertEqual(lv["play track"], "error")
        self.assertEqual(lv["ceny"], "warn")

    def test_kids_with_telemetry(self):
        (self.repo / "pubspec.yaml").write_text("dependencies:\n  ol1n_telemetry:\n")
        lv = self.levels(app(profile="kids"))
        self.assertEqual(lv["telemetrie"], "error")

    def test_missing_checkout(self):
        rows = distctl.doctor_checks(app(name="Nope", slug="nope", repo="lioilsources/Nope", folder="Nope"))
        self.assertEqual(rows[0][0], "error")
        self.assertIn("--path", rows[0][2])

    def test_path_overrides_dev_root(self):
        other = Path(self.tmp.name) / "elsewhere" / "Checkout"
        (other / "docs").mkdir(parents=True)
        (other / "docs/privacy.html").write_text("x")
        lv = {c: l for l, c, _ in distctl.doctor_checks(app(), str(other))}
        self.assertEqual(lv["docs/privacy.html"], "ok")
        self.assertEqual(self.levels(app())["docs/privacy.html"], "error")

    def caller(self, app_dir=".", name="Demo", bundle="com.ol1n.demo"):
        (self.repo / ".github/workflows/release.yml").write_text(
            "jobs:\n  ios:\n    uses: lioilsources/Distribution/.github/workflows/release-ios.yml@v1\n"
            f"    with:\n      app_dir: '{app_dir}'\n      app_name: {name}\n      bundle_id: {bundle}\n"
            "  android:\n    uses: lioilsources/Distribution/.github/workflows/release-android.yml@v1\n"
            f"    with:\n      app_dir: '{app_dir}'\n      app_name: {name}\n      bundle_id: {bundle}\n")

    def test_caller_workflow_accepted(self):
        self.caller()
        rows = distctl.doctor_checks(app())
        lv = {c: lvl for lvl, c, _ in rows}
        self.assertEqual(lv["release.yml"], "ok")  # one row for both platforms
        self.assertIn(("ok", "release.yml", "caller ios+android @v1"), rows)
        self.assertNotIn("release-ios.yml", lv)
        self.assertEqual(lv["firebase skupina"], "ok")  # read from the reusable workflow

    def test_caller_with_placeholders_is_error(self):
        self.caller(name="AppName", bundle="com.ol1n.appname")
        self.assertEqual(self.levels(app())["release.yml ios"], "error")
        self.caller(bundle="com.ol1n.other")
        self.assertEqual(self.levels(app(bundle_id="com.ol1n.demo"))["release.yml android"], "error")

    def test_gradle_wrapper_minimum(self):
        w = self.repo / "android/gradle/wrapper"
        w.mkdir(parents=True)
        f = w / "gradle-wrapper.properties"
        f.write_text("distributionUrl=https\\://services.gradle.org/distributions/gradle-9.1.0-all.zip\n")
        self.assertEqual(self.levels(app())["gradle wrapper"], "warn")
        f.write_text("distributionUrl=https\\://services.gradle.org/distributions/gradle-9.3.1-bin.zip\n")
        self.assertEqual(self.levels(app())["gradle wrapper"], "ok")
        f.write_text("distributionUrl=https\\://services.gradle.org/distributions/gradle-10.0-all.zip\n")
        self.assertEqual(self.levels(app())["gradle wrapper"], "ok")

    def test_dart_defines_checked_by_key_name(self):
        from unittest import mock
        self.caller()
        out = types.SimpleNamespace(returncode=0, stdout="AVATAR_API_URL=https://x OTHER=1\n")
        with mock.patch.object(distctl.subprocess, "run", return_value=out):
            self.assertEqual(self.levels(app(repo="lioilsources/Demo", dart_defines=["AVATAR_API_URL"]))["DART_DEFINES"], "ok")
            lv = distctl.doctor_checks(app(repo="lioilsources/Demo", dart_defines=["MISSING_URL"]))
        row = next(r for r in lv if r[1] == "DART_DEFINES")
        self.assertEqual(row[0], "error")
        self.assertNotIn("https://x", row[2])  # values are never printed
        self.assertNotIn("DART_DEFINES", self.levels(app()))

    def test_bundle_ids_against_registry(self):
        (self.repo / "android/app").mkdir(parents=True)
        (self.repo / "android/app/build.gradle.kts").write_text('    applicationId = "com.ol1n.demo_app"\n')
        (self.repo / "ios/Runner.xcodeproj").mkdir(parents=True)
        (self.repo / "ios/Runner.xcodeproj/project.pbxproj").write_text(
            "PRODUCT_BUNDLE_IDENTIFIER = com.ol1n.demo;\nPRODUCT_BUNDLE_IDENTIFIER = com.ol1n.demo.RunnerTests;\n")
        a = app(bundle_id="com.ol1n.demo")
        lv = self.levels(a)
        self.assertEqual(lv["android applicationId"], "error")
        self.assertEqual(lv["ios bundle id"], "ok")
        (self.repo / "android/app/build.gradle.kts").write_text('    applicationId = "com.ol1n.demo"\n')
        self.assertEqual(self.levels(a)["android applicationId"], "ok")

    def test_template_listing_and_privacy_warn(self):
        (self.repo / "store/listing").mkdir(parents=True)
        tpl = (ROOT / "templates/app/store/listing/en.json").read_text()
        (self.repo / "store/listing/en.json").write_text(tpl)
        (self.repo / "docs/privacy.html").write_text((ROOT / "templates/app/docs/privacy.html").read_text())
        lv = self.levels(app())
        self.assertEqual(lv["listing en.json"], "warn")
        self.assertEqual(lv["docs/privacy.html"], "warn")

    def test_cli_exit_code_on_error(self):
        reg = Path(self.tmp.name) / "apps.json"
        reg.write_text(json.dumps({"version": 1, "apps": [app()]}))
        old, distctl.REGISTRY = distctl.REGISTRY, reg
        try:
            with redirect_stdout(io.StringIO()):
                self.assertEqual(distctl.main(["doctor", "demo"]), 1)
        finally:
            distctl.REGISTRY = old


class SecretsAndChecklistTest(unittest.TestCase):
    def test_dry_run_lists_names_only(self):
        rows = distctl.secrets_plan(app(repo="lioilsources/Demo"))
        names = [n for n, _, _ in rows]
        self.assertIn("ANDROID_KEYSTORE_BASE64", names)
        self.assertIn("IOS_PROVISION_PROFILE_BASE64", names)
        self.assertEqual(len(names), len(set(names)))
        src = dict((n, s) for n, s, _ in rows)
        self.assertIn("google-services.json", src["FIREBASE_ANDROID_APP_ID"])

    def test_firebase_app_id_from_argument(self):
        rows = distctl.secrets_plan(app(repo="lioilsources/Demo", folder="NoSuchFolderX",
                                        firebase_app_id="1:123:android:abc123"))
        row = [r for r in rows if r[0] == "FIREBASE_ANDROID_APP_ID"][0]
        self.assertEqual(row[1:], ("arg:--firebase-app-id", True))

    def test_new_keystore_counts_as_available(self):
        rows = distctl.secrets_plan(app(repo="lioilsources/Demo", folder="NoSuchFolderX", new_keystore=True))
        row = [r for r in rows if r[0] == "ANDROID_KEYSTORE_BASE64"][0]
        self.assertEqual(row[1:], ("new:--new-keystore", True))

    def test_machine_env_is_parsed(self):
        from dctl import common
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "distctl.env"
            f.write_text('# ids\nDISTCTL_ASC_KEY_ID=ABC123\nDISTCTL_ASC_ISSUER="u-u"\n')
            old, common.MACHINE_ENV = common.MACHINE_ENV, f
            try:
                self.assertEqual(common.machine_env(), {"DISTCTL_ASC_KEY_ID": "ABC123", "DISTCTL_ASC_ISSUER": "u-u"})
            finally:
                common.MACHINE_ENV = old

    def test_missing_sources_get_hints_and_apply_refused(self):
        rows = [("IOS_PROVISION_PROFILE_BASE64", "file:Apple/<folder>/*.mobileprovision", False),
                ("FIREBASE_SERVICE_ACCOUNT_KEY", "file:Android/_GoogleConsole/Firebase", False),
                ("IOS_TEAM_ID", "vault", None)]
        hints = distctl.missing_hints(rows)
        self.assertEqual(len(hints), 2)
        self.assertTrue(any("provision" in h for h in hints))
        with tempfile.TemporaryDirectory() as d:
            reg = Path(d) / "apps.json"
            reg.write_text(json.dumps({"version": 1, "apps": [app(repo="lioilsources/Demo", folder="NoSuchFolderX")]}))
            old, distctl.REGISTRY = distctl.REGISTRY, reg
            buf = io.StringIO()
            try:
                with redirect_stdout(buf):
                    self.assertEqual(distctl.main(["secrets", "sync", "demo"]), 1)
                    self.assertEqual(distctl.main(["secrets", "sync", "demo", "--apply"]), 2)
            finally:
                distctl.REGISTRY = old
            self.assertIn("bootstrap-machine", buf.getvalue())
            self.assertIn("MISSING IOS_PROVISION_PROFILE_BASE64", buf.getvalue())

    def test_repo_needs_owner(self):
        errs = distctl.check_registry([app(repo="Avatar")])
        self.assertTrue(any("vlastník/název" in e for e in errs))

    def test_checklist_has_no_ids_and_names_account(self):
        text = distctl.checklist(app(bundle_id="com.ol1n.demo", repo="lioilsources/Demo", profile="kids"))
        self.assertIn("„Ol1n“", text)
        self.assertIn("com.ol1n.demo", text)
        self.assertIn("Families", text)
        self.assertIn("production", text)
        self.assertNotIn("Data Not Collected", text)

    def test_cli_registry_check(self):
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = distctl.main(["registry", "check"])
        self.assertEqual(rc, 0, buf.getvalue())


if __name__ == "__main__":
    unittest.main()
