"""Tests for the dctl subcommands of bin/distctl. Stdlib only, temp dirs, no network."""
import importlib.machinery
import importlib.util
import io
import json
import os
import subprocess
import sys
import tempfile
import types
import unittest
from contextlib import redirect_stdout
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
_loader = importlib.machinery.SourceFileLoader("distctl_t2", str(ROOT / "bin" / "distctl"))
_spec = importlib.util.spec_from_loader("distctl_t2", _loader)
distctl = importlib.util.module_from_spec(_spec)
_loader.exec_module(distctl)

from dctl import common, forms, newapp, provision, release, store  # noqa: E402  (path set by bin/distctl)

CORE = types.SimpleNamespace(**vars(distctl))


def app(**kw):
    base = {k: None for k in distctl.FIELDS}
    base.update(slug="demo", name="Demo", folder="Demo", repo="lioilsources/Demo",
                bundle_id="com.ol1n.demo", profile="game", langs=["en", "cs"])
    base.update(kw)
    return base


def good_repo(root: Path, version="1.2.3"):
    (root / ".github/workflows").mkdir(parents=True)
    (root / ".github/workflows/release-ios.yml").write_text("x")
    (root / ".github/workflows/release-android.yml").write_text("groups: alfa\n  track: production\n")
    (root / "docs").mkdir()
    (root / "docs/privacy.html").write_text("x")
    (root / "docs/support.html").write_text("x")
    (root / "pubspec.yaml").write_text(f"name: demo\nversion: {version}+7\n")


class EnvCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.env = {k: os.environ.get(k) for k in ("DEV_ROOT", "DISTCTL_OWNER_SAID", "DISTCTL_ALLOW_SECRET_LIST")}
        os.environ["DEV_ROOT"] = self.tmp.name
        os.environ.pop("DISTCTL_OWNER_SAID", None)
        os.environ.pop("DISTCTL_ALLOW_SECRET_LIST", None)
        self.repo = Path(self.tmp.name) / "Demo"
        self.repo.mkdir()

    def tearDown(self):
        for k, v in self.env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        self.tmp.cleanup()


class ReleaseTest(EnvCase):
    def errors(self, tag, store=False):
        return [m for lvl, m in release.preflight(app(), tag, store, CORE) if lvl == "error"]

    def test_alpha_tag_needs_no_owner_word(self):
        good_repo(self.repo)
        self.assertEqual(self.errors("v1.2.3-alpha.1"), [])

    def test_plain_tag_needs_owner_word(self):
        good_repo(self.repo)
        self.assertTrue(any("vydej do obchodu" in e for e in self.errors("v1.2.3")))
        os.environ["DISTCTL_OWNER_SAID"] = "vydej do obchodu"
        self.assertEqual(self.errors("v1.2.3"), [])
        os.environ["DISTCTL_OWNER_SAID"] = "ok"
        self.assertTrue(self.errors("v1.2.3"))

    def test_version_mismatch_and_bad_tag(self):
        good_repo(self.repo, version="1.2.4")
        self.assertTrue(any("pubspec" in e for e in self.errors("v1.2.3-beta.2")))
        self.assertTrue(self.errors("1.2.3"))
        self.assertTrue(self.errors("v1.2.3-rc.1"))

    def test_store_needs_whats_new(self):
        good_repo(self.repo)
        os.environ["DISTCTL_OWNER_SAID"] = "vydej do obchodu"
        self.assertTrue(any("store/listing" in e for e in self.errors("v1.2.3", store=True)))
        (self.repo / "store/listing").mkdir(parents=True)
        (self.repo / "store/listing/en.json").write_text(json.dumps({"name": "x"}))
        self.assertTrue(any("whats_new" in e for e in self.errors("v1.2.3", store=True)))
        (self.repo / "store/listing/en.json").write_text(json.dumps({"name": "x", "whats_new": "• y"}))
        self.assertEqual(self.errors("v1.2.3", store=True), [])

    def test_doctor_error_stops(self):
        (self.repo / "pubspec.yaml").write_text("version: 1.2.3\n")
        self.assertTrue(any("doctor" in e for e in self.errors("v1.2.3-alpha.1")))

    def test_cli_dry_run_prints_tag_commands(self):
        good_repo(self.repo)
        reg = Path(self.tmp.name) / "apps.json"
        reg.write_text(json.dumps({"version": 1, "apps": [app()]}))
        buf = io.StringIO()
        old = distctl.REGISTRY
        distctl.REGISTRY = reg
        try:
            with redirect_stdout(buf):
                rc = distctl.main(["release", "demo", "--tag", "v1.2.3-alpha.1"])
        finally:
            distctl.REGISTRY = old
        self.assertEqual(rc, 0, buf.getvalue())
        self.assertIn("push origin v1.2.3-alpha.1", buf.getvalue())
        self.assertIn("dry run", buf.getvalue())


LISTING = {"name": "Demo: Space Shooter", "subtitle": "Roguelike arcade", "keywords": "shmup,retro",
           "promo": "New", "short": "Shoot things.", "description": "Long text.", "whats_new": "• x"}


class StoreTest(EnvCase):
    def test_validate_limits_and_fields(self):
        self.assertEqual(store.validate({"en": LISTING}), [])
        bad = dict(LISTING, name="x" * 31, keywords="a, b", extra="y")
        errs = "\n".join(store.validate({"en": bad, "xx": {"name": "n", "description": "d"}}))
        self.assertIn("en.name: 31", errs)
        self.assertIn("čárky bez mezer", errs)
        self.assertIn("neznámé pole extra", errs)
        self.assertIn("xx: neznámý jazyk", errs)
        self.assertIn("Play dovolí 500", "\n".join(store.validate({"en": dict(LISTING, whats_new="w" * 501)})))

    def test_push_plan_covers_both_stores(self):
        reqs = store.push_plan(app(play_package="com.ab.demo"), {"en": LISTING, "cs": LISTING})
        lines = [r.line() for r in reqs]
        self.assertTrue(any("appInfoLocalizations" in l and '"locale": "cs"' in l for l in lines))
        self.assertTrue(any("appStoreVersionLocalizations" in l and "promotionalText" in l for l in lines))
        self.assertTrue(any("/applications/com.ab.demo/edits/{editId}/listings/cs-CZ" in l for l in lines))
        self.assertTrue(lines[-1].startswith("play POST") and lines[-1].split()[2].endswith(":commit"))

    def test_iap_sync_prices_only_from_tiers(self):
        plan = distctl.iap_plan(app(), {"products": [{"id": "cars", "tier": "pack"}, {"id": "all", "tier": "all"}]})
        reqs = store.iap_sync_plan(app(), plan, {})
        play = [r for r in reqs if r.api == "play"]
        micros = {r.body["sku"]: r.body["defaultPrice"]["priceMicros"] for r in play}
        self.assertEqual(micros["com.ol1n.demo.pack.cars"], "990000")
        self.assertEqual(micros["com.ol1n.demo.all"], "4990000")
        self.assertEqual(micros["com.ol1n.demo.all_s2"], "2990000")
        self.assertTrue(all(r.body["purchaseType"] == "managedUser" for r in play))
        asc = [r for r in reqs if r.path == "/v2/inAppPurchases"]
        self.assertTrue(all(r.body["data"]["attributes"]["inAppPurchaseType"] == "NON_CONSUMABLE" for r in asc))

    def test_template_listing_is_valid(self):
        listings = {f.stem: json.loads(f.read_text()) for f in (ROOT / "templates/app/store/listing").glob("*.json")}
        self.assertEqual(set(listings), {"en", "cs"})
        self.assertEqual(store.validate(listings), [])

    def test_template_products_follow_tiers(self):
        products = json.loads((ROOT / "templates/app/store/products.json").read_text())
        plan = distctl.iap_plan(app(), products)
        self.assertIn("4.99", {p["price_usd"] for p in plan})


class FormsTest(unittest.TestCase):
    def table(self, **kw):
        return dict(forms.answers(app(**kw)))

    def test_kids_never_measure(self):
        t = self.table(profile="kids", telemetry=True)
        self.assertEqual(t["App Privacy / Data safety"], forms.NO_DATA)
        self.assertIn("Families", t["Cílová skupina (Play)"])

    def test_telemetry_changes_label(self):
        self.assertIn("Usage Data", self.table(telemetry=True)["App Privacy / Data safety"])
        self.assertEqual(self.table(telemetry=False)["App Privacy / Data safety"], forms.NO_DATA)

    def test_contact_and_privacy_url(self):
        t = self.table()
        self.assertEqual(t["Kontakt"], "business@olin.now")
        self.assertEqual(t["Privacy URL"], "https://lioilsources.github.io/Demo/privacy.html")

    def test_api_plan_marks_unverified(self):
        lines = [r.line() for r in forms.api_plan(app())]
        self.assertTrue(any("ageRatingDeclarations" in l for l in lines))
        self.assertTrue(any("⚠" in l for l in lines))


class ProvisionTest(EnvCase):
    def test_steps_order_and_owner_step(self):
        s = provision.steps(app(), CORE)
        self.assertEqual([x["id"] for x in s], ["app-id", "profile", "app-record", "alfa", "firebase", "keystore"])
        rec = s[2]
        self.assertEqual(rec["who"], "Olin")
        self.assertIn("fastlane produce create --app_identifier com.ol1n.demo", rec["cmd"])
        self.assertIn("--project <p2>", s[4]["cmd"])

    def test_needs_bundle_id(self):
        with self.assertRaises(distctl.Fail):
            provision.steps(app(bundle_id=None), CORE)

    def test_asc_helpers_importable(self):
        prov = common.load_script("asc-provision")
        self.assertTrue(hasattr(prov, "token") and hasattr(prov, "ASC") and hasattr(prov, "bundle_id"))


class NewAppTest(EnvCase):
    def test_new_copies_template_and_registers(self):
        reg = Path(self.tmp.name) / "apps.json"
        reg.write_text(json.dumps({"version": 1, "apps": [app(slug="zzz", name="Zzz", bundle_id="com.ol1n.zzz")]}))
        (self.repo / "store").mkdir()
        (self.repo / "store/products.json").write_text("{}")
        core = types.SimpleNamespace(**dict(vars(distctl), REGISTRY=reg))
        args = types.SimpleNamespace(slug="moje-appka", name="Moje Appka", repo="lioilsources/MojeAppka",
                                     path=str(self.repo), dir=None, profile="kids", stack="flutter", bundle_id=None)
        with redirect_stdout(io.StringIO()):
            self.assertEqual(newapp.cmd_new(args, core), 0)
        data = json.loads(reg.read_text())
        e = next(a for a in data["apps"] if a["slug"] == "moje-appka")
        self.assertEqual(e["bundle_id"], "com.ol1n.mojeappka")
        self.assertEqual(e["firebase_project"], "p2")
        self.assertIs(e["telemetry"], False)
        self.assertEqual(distctl.check_registry(data["apps"]), [])
        self.assertTrue((self.repo / "store/listing/en.json").is_file())
        self.assertEqual((self.repo / "store/products.json").read_text(), "{}")  # never overwritten
        with self.assertRaises(distctl.Fail):
            newapp.cmd_new(args, core)


class ReusableWorkflowTest(unittest.TestCase):
    def test_generated_files_are_current(self):
        rc = subprocess.run([sys.executable, str(ROOT / "scripts/gen-reusable.py"), "--check"],
                            capture_output=True, text=True)
        self.assertEqual(rc.returncode, 0, rc.stdout)

    def test_no_literals_left_and_alfa(self):
        for name in ("release-ios.yml", "release-android.yml"):
            text = (ROOT / ".github/workflows" / name).read_text()
            self.assertIn("workflow_call:", text)
            for lit in ("tyrian_mobile", "com.ol1n.kiran", "Kiran"):
                self.assertNotIn(lit, text, name)
        self.assertIn("groups: alfa", (ROOT / "workflows/release-android.yml").read_text())

    def test_template_caller_pinned(self):
        text = (ROOT / "templates/app/.github/workflows/release.yml").read_text()
        self.assertEqual(text.count(".yml@v1"), 2)
        self.assertEqual(text.count("secrets: inherit"), 2)


if __name__ == "__main__":
    unittest.main()
