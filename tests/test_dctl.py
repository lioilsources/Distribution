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
from unittest import mock
from contextlib import redirect_stdout
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
_loader = importlib.machinery.SourceFileLoader("distctl_t2", str(ROOT / "bin" / "distctl"))
_spec = importlib.util.spec_from_loader("distctl_t2", _loader)
distctl = importlib.util.module_from_spec(_spec)
_loader.exec_module(distctl)

from dctl import common, forms, newapp, provision, release, store, testflight  # noqa: E402  (path set by bin/distctl)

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
        os.environ["DISTCTL_ALLOW_SECRET_LIST"] = "0"  # no gh calls in tests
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
    def setUp(self):
        super().setUp()
        self._plan = CORE.secrets_plan
        CORE.secrets_plan = distctl.secrets_plan = lambda a: [("IOS_TEAM_ID", "vault", None)]  # sources present

    def tearDown(self):
        CORE.secrets_plan = distctl.secrets_plan = self._plan
        super().tearDown()

    def errors(self, tag, store=False):
        return [m for lvl, m in release.preflight(app(), tag, store, CORE) if lvl == "error"]

    def test_missing_secret_sources_stop_dry_run(self):
        good_repo(self.repo)
        CORE.secrets_plan = lambda a: [("ANDROID_KEYSTORE_BASE64",
                                         "file:Android/<folder>/upload-keystore.jks", False)]
        errs = self.errors("v1.2.3-alpha.1")
        self.assertTrue(any("ANDROID_KEYSTORE_BASE64" in e and "keystore" in e for e in errs), errs)

    def test_watch_command_has_owner(self):
        good_repo(self.repo)
        reg = Path(self.tmp.name) / "apps.json"
        reg.write_text(json.dumps({"version": 1, "apps": [app()]}))
        buf = io.StringIO()
        old, distctl.REGISTRY = distctl.REGISTRY, reg
        try:
            with redirect_stdout(buf):
                release.cmd_release(types.SimpleNamespace(slug="demo", tag="v1.2.3-alpha.1", store=False,
                                                          apply=False, path=None), CORE)
        finally:
            distctl.REGISTRY = old
        self.assertIn("gh run watch --repo lioilsources/Demo", buf.getvalue())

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

    def test_template_products_empty(self):
        products = json.loads((ROOT / "templates/app/store/products.json").read_text())
        self.assertEqual(products["products"], [])
        self.assertEqual(distctl.iap_plan(app(), products), [])


class FormsTest(unittest.TestCase):
    def table(self, collected=(), **kw):
        f = {"data_collected": None if collected is None else list(collected)}
        return dict(forms.answers(app(**kw), f))

    def test_kids_never_measure(self):
        t = self.table(profile="kids", telemetry=True)
        self.assertEqual(t["App Privacy / Data safety"], forms.NO_DATA)
        self.assertIn("Families", t["Cílová skupina (Play)"])

    def test_telemetry_changes_label(self):
        self.assertIn("Usage Data", self.table(telemetry=True)["App Privacy / Data safety"])
        self.assertEqual(self.table(telemetry=False)["App Privacy / Data safety"], forms.NO_DATA)

    def test_without_data_collected_nothing_is_claimed(self):
        t = self.table(collected=None)
        self.assertEqual(t["App Privacy / Data safety"], forms.FILL_IN)
        self.assertNotIn("Data Not Collected", " ".join(t.values()))
        self.assertIn("doplň", t["Věkové hodnocení / IARC"])

    def test_photos_and_face_are_declared(self):
        t = self.table(collected=["photos", "face", "user_content"])
        privacy = t["App Privacy / Data safety"]
        self.assertNotIn("Data Not Collected", privacy)
        self.assertIn("Photos", privacy)
        self.assertIn("Biometric", privacy)
        self.assertIn("uživatelský obsah ano", t["Věkové hodnocení / IARC"])

    def test_face_means_adults_only(self):
        t = self.table(collected=["photos", "face"])
        self.assertIn("jen 18+", t["Cílová skupina (Play)"])
        self.assertIn("ASC věk 18+", t["Věkové hodnocení / IARC"])
        self.assertIn("13+ / 18+", self.table(collected=["photos"])["Cílová skupina (Play)"])
        t = dict(forms.answers(app(), {"data_collected": [], "min_age": 16}))
        self.assertIn("jen 16+", t["Cílová skupina (Play)"])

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
                                     path=str(self.repo), dir=None, profile="kids", stack="flutter", bundle_id=None,
                                     iap=False)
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

    def test_new_fills_placeholders_docs_and_forms(self):
        reg = Path(self.tmp.name) / "apps.json"
        reg.write_text(json.dumps({"version": 1, "apps": []}))
        (self.repo / "docs").mkdir()
        (self.repo / "docs/support.html").write_text("mine")
        core = types.SimpleNamespace(**dict(vars(distctl), REGISTRY=reg))
        args = types.SimpleNamespace(slug="avatar", name="Avatar Studio", repo="Avatar", path=str(self.repo),
                                     dir="app", profile="app", stack="flutter",
                                     bundle_id="com.ol1n.avatarStudio", iap=False)
        with redirect_stdout(io.StringIO()):
            self.assertEqual(newapp.cmd_new(args, core), 0)
        wf = (self.repo / ".github/workflows/release.yml").read_text()
        self.assertIn("app_dir: 'app'", wf)
        self.assertIn("app_name: AvatarStudio", wf)
        self.assertIn("bundle_id: com.ol1n.avatarStudio", wf)
        self.assertIn("vars.DART_DEFINES", wf)
        for marker in distctl.TEMPLATE_MARKERS:
            self.assertNotIn(marker, wf)
        privacy = (self.repo / "docs/privacy.html").read_text()
        self.assertIn("lioilsources.github.io/Avatar/privacy.html", privacy)
        self.assertIn("business@olin.now", privacy)
        self.assertTrue((self.repo / "docs/index.html").is_file())
        self.assertEqual((self.repo / "docs/support.html").read_text(), "mine")
        f = json.loads((self.repo / "store/forms.json").read_text())
        self.assertIs(f["iap"], False)
        self.assertIsNone(f["data_collected"])
        self.assertEqual(json.loads((self.repo / "store/products.json").read_text())["products"], [])
        e = json.loads(reg.read_text())["apps"][0]
        self.assertEqual(e["repo"], "lioilsources/Avatar")
        rows = {c: l for l, c, _ in distctl.doctor_checks(e, str(self.repo))}
        self.assertEqual(rows["release.yml"], "ok")

    def test_new_dry_run_writes_nothing(self):
        reg = Path(self.tmp.name) / "apps.json"
        reg.write_text(json.dumps({"version": 1, "apps": []}))
        before = reg.read_text()
        core = types.SimpleNamespace(**dict(vars(distctl), REGISTRY=reg))
        args = types.SimpleNamespace(slug="avatar", name="Avatar Studio", repo="Avatar", path=str(self.repo),
                                     dir="app", profile="app", stack="flutter", bundle_id=None, iap=False,
                                     dry_run=True, backend=["AVATAR_API_URL"])
        buf = io.StringIO()
        with redirect_stdout(buf):
            self.assertEqual(newapp.cmd_new(args, core), 0)
        self.assertIn(".github/workflows/release.yml", buf.getvalue())
        self.assertEqual(reg.read_text(), before)
        self.assertFalse((self.repo / ".github").exists())
        args.dry_run = False
        with redirect_stdout(io.StringIO()):
            newapp.cmd_new(args, core)
        self.assertEqual(json.loads(reg.read_text())["apps"][0]["dart_defines"], ["AVATAR_API_URL"])


FAKE_PHONE = "+420 111 222 333"   # made up; the real contact never enters this repo
FAKE_PASSWORD = "kod-918273"


def beta_texts(**kw):
    data = {"sign_in_required": True, "review_notes": "Sign in with the demo account.",
            "description": {"en": "Shift planning for crews.", "cs": "Plánování směn."},
            "what_to_test": {"en": "Sign in and open a shift."}}
    data.update(kw)
    return data


class FakeAsc:
    """Stands in for the App Store Connect API: canned GET answers, every call recorded."""

    def __init__(self, external="READY_FOR_BETA_SUBMISSION", group="Pilot", internal=False,
                 processing="VALID", in_group=False, fail_on=None):
        self.external, self.group, self.internal = external, group, internal
        self.processing, self.in_group, self.fail_on = processing, in_group, fail_on
        self.calls = []

    def call(self, method, path, query=None, body=None):
        self.calls.append((method, path, body))
        if self.fail_on == (method, path):
            raise testflight.ApiError(f"ASC {method} {path}: HTTP 409 ENTITY_ERROR")
        if method != "GET":
            return {}
        if path == "apps":
            return {"data": [{"id": "A1"}]}
        if path == "apps/A1/betaGroups":
            groups = [{"id": "G0", "attributes": {"name": "Alfa", "isInternalGroup": True}}]
            if self.group:
                groups.append({"id": "G1", "attributes": {"name": self.group, "isInternalGroup": self.internal}})
            return {"data": groups}
        if path == "builds":
            return {"data": [{"id": "B1", "attributes": {"version": "5", "processingState": self.processing},
                              "relationships": {"preReleaseVersion": {"data": {"id": "P1"}},
                                                "buildBetaDetail": {"data": {"id": "D1"}}}}],
                    "included": [{"type": "preReleaseVersions", "id": "P1", "attributes": {"version": "0.1.0"}},
                                 {"type": "buildBetaDetails", "id": "D1",
                                  "attributes": {"externalBuildState": self.external}}]}
        if path == "apps/A1/betaAppReviewDetail":
            return {"data": {"id": "A1", "attributes": {"contactPhone": FAKE_PHONE, "demoAccountRequired": False}}}
        if path == "apps/A1/betaAppLocalizations":
            return {"data": [{"id": "L1", "attributes": {"locale": "en-US"}}]}
        if path == "builds/B1/betaBuildLocalizations":
            return {"data": []}
        if path == "betaGroups/G1/builds":
            return {"data": [{"id": "B1"}] if self.in_group else []}
        raise AssertionError(f"unexpected GET {path}")

    def writes(self):
        return [(m, p) for m, p, _ in self.calls if m != "GET"]


class Prompts:
    """Scripted terminal: answers in order, everything shown is kept for the leak checks."""

    def __init__(self, *answers, secrets=()):
        self.answers, self.secrets, self.shown = list(answers), list(secrets), []

    def ask(self, prompt):
        self.shown.append(prompt)
        return self.answers.pop(0)

    def ask_secret(self, prompt):
        self.shown.append(prompt)
        return self.secrets.pop(0)

    def out(self, line=""):
        self.shown.append(line)

    def text(self):
        return "\n".join(self.shown)


class TestFlightTest(EnvCase):
    CONTACT = {"first": "Jan", "last": "Novák", "phone": FAKE_PHONE}

    def setUp(self):
        super().setUp()
        self.notes = Path(self.tmp.name) / "formulare.md"
        self._contact_env = os.environ.get("DISTCTL_CONTACT_FILE")
        os.environ["DISTCTL_CONTACT_FILE"] = str(self.notes)   # never the real private notes

    def tearDown(self):
        if self._contact_env is None:
            os.environ.pop("DISTCTL_CONTACT_FILE", None)
        else:
            os.environ["DISTCTL_CONTACT_FILE"] = self._contact_env
        super().tearDown()

    def review(self, api, prompts, texts=None, contact=None):
        return testflight.run_review(app(), texts or beta_texts(), "Pilot", api, contact or self.CONTACT,
                                     ask=prompts.ask, ask_secret=prompts.ask_secret, out=prompts.out)

    def test_group_is_external_without_public_link(self):
        reqs = testflight.group_plan(app(), "Pilot")
        post = [r for r in reqs if r.method == "POST"]
        self.assertEqual(len(post), 1)
        attrs = post[0].body["data"]["attributes"]
        self.assertEqual(attrs["name"], "Pilot")
        self.assertIs(attrs["isInternalGroup"], False)
        self.assertIs(attrs["publicLinkEnabled"], False)
        self.assertIn("com.ol1n.demo", reqs[0].path)

    def test_texts_file_found_in_app_dir_or_repo_root(self):
        self.assertIn("--path", testflight.load_texts(None, app())[1][0])
        self.assertIn("chybí store/beta.json", testflight.load_texts(self.repo, app())[1][0])
        (self.repo / "store").mkdir()
        (self.repo / "store/beta.json").write_text(json.dumps(beta_texts()))
        texts, problems = testflight.load_texts(self.repo, app(dir="apps/mobile"))
        self.assertEqual((problems, texts["description"]["cs"]), ([], "Plánování směn."))
        (self.repo / "apps/mobile/store").mkdir(parents=True)
        (self.repo / "apps/mobile/store/beta.json").write_text(json.dumps(beta_texts(group="Firmy")))
        self.assertEqual(testflight.load_texts(self.repo, app(dir="apps/mobile"))[0]["group"], "Firmy")

    def test_texts_file_rejects_credentials_phone_and_gaps(self):
        (self.repo / "store").mkdir()
        f = self.repo / "store/beta.json"
        for data, expect in [
            (beta_texts(demo_password="x"), "neznámé pole 'demo_password'"),
            (beta_texts(description={"cs": "Popis"}), "description nemá 'en'"),
            (beta_texts(what_to_test={"en": " "}), "what_to_test.en je prázdné"),
            (beta_texts(what_to_test={"en": "ok", "xx": "ok"}), "what_to_test.xx: neznámý jazyk"),
            (beta_texts(review_notes=""), "sign_in_required chce review_notes"),
            (beta_texts(review_notes=f"Call {FAKE_PHONE}."), "review_notes obsahuje telefonní číslo"),
            (beta_texts(description={"en": "x" * 4001}), "4001 znaků"),
            (beta_texts(sign_in_required="yes"), "sign_in_required je true nebo false"),
        ]:
            f.write_text(json.dumps(data))
            texts, problems = testflight.load_texts(self.repo, app())
            self.assertIsNone(texts, expect)
            self.assertIn(expect, "\n".join(problems))
        f.write_text("{not json")
        self.assertIn("neplatný JSON", testflight.load_texts(self.repo, app())[1][0])

    def test_contact_comes_from_the_labelled_line_of_private_notes(self):
        self.assertEqual(testflight.read_contact(), {"first": None, "last": None, "phone": None})
        label = testflight.CONTACT_LABEL
        for line in (f"- {label}: Jan Novák, {FAKE_PHONE}, business@olin.now. <!-- zdroj: Petr Starý -->",
                     f"| {label} | jméno Jan Novák | telefon {FAKE_PHONE} |",
                     f"- **{label}:** kontaktní osoba je Jan Novák (tel. {FAKE_PHONE})"):
            self.notes.write_text(f"# Formuláře\n\n| Kontakt | business@olin.now | totéž |\n{line}\n")
            self.assertEqual(testflight.read_contact(), self.CONTACT, line)
        self.notes.write_text(f"- {label}: {FAKE_PHONE}\n")
        self.assertEqual(testflight.read_contact(), {"first": None, "last": None, "phone": FAKE_PHONE})
        self.assertEqual(testflight.mask(testflight.e164(FAKE_PHONE)), "…33")
        self.assertEqual(testflight.mask("abc"), "…")

    def test_review_fills_submits_and_never_shows_phone_or_password(self):
        api, term = FakeAsc(), Prompts("demo@example.com", "ano", secrets=[FAKE_PASSWORD])
        self.assertEqual(self.review(api, term), 0)
        self.assertEqual(api.writes(), [
            ("PATCH", "betaAppReviewDetails/A1"),
            ("PATCH", "betaAppLocalizations/L1"),          # en-US exists
            ("POST", "betaAppLocalizations"),              # cs is new
            ("POST", "betaBuildLocalizations"),
            ("POST", "betaAppReviewSubmissions"),
            ("POST", "betaGroups/G1/relationships/builds"),
        ])
        bodies = {p: b for m, p, b in api.calls if m != "GET"}
        detail = bodies["betaAppReviewDetails/A1"]["data"]["attributes"]
        self.assertEqual(detail["contactPhone"], "+420111222333")
        self.assertEqual(detail["contactEmail"], "business@olin.now")
        self.assertEqual((detail["demoAccountName"], detail["demoAccountPassword"], detail["demoAccountRequired"]),
                         ("demo@example.com", FAKE_PASSWORD, True))
        self.assertEqual(bodies["betaAppLocalizations"]["data"]["attributes"]["privacyPolicyUrl"],
                         "https://lioilsources.github.io/Demo/privacy.html")
        self.assertEqual(bodies["betaAppReviewSubmissions"]["data"]["relationships"]["build"]["data"]["id"], "B1")
        shown = term.text()
        self.assertIn("Souhrn: Demo, build 0.1.0 (5) → skupina Pilot", shown)
        self.assertIn("telefon …33", shown)
        for secret in (FAKE_PHONE, "111 222", "111222", FAKE_PASSWORD, "demo@example.com"):
            self.assertNotIn(secret, shown)
        # the summary and the question come before the first write
        self.assertLess(shown.index("Odeslat do Beta App Review?"), shown.index("ok    kontakt"))

    def test_review_without_ano_writes_nothing(self):
        for answer in ("ne", "", "yes"):
            api, term = FakeAsc(), Prompts("demo@example.com", answer, secrets=[FAKE_PASSWORD])
            self.assertEqual(self.review(api, term), 1)
            self.assertEqual(api.writes(), [])
            self.assertIn("nic nezapsalo", term.text())

    def test_review_asks_for_missing_contact_phone_without_echo(self):
        api = FakeAsc()
        term = Prompts("Jan", "Novák", "ano", secrets=["123", FAKE_PHONE])   # first phone is malformed
        texts = beta_texts(sign_in_required=False, review_notes="")
        self.assertEqual(self.review(api, term, texts, {"first": None, "last": None, "phone": None}), 0)
        detail = [b for m, p, b in api.calls if p == "betaAppReviewDetails/A1"][0]["data"]["attributes"]
        self.assertEqual((detail["contactFirstName"], detail["contactLastName"]), ("Jan", "Novák"))
        self.assertEqual(detail["contactPhone"], "+420111222333")
        self.assertIs(detail["demoAccountRequired"], False)
        self.assertNotIn("demoAccountPassword", detail)
        self.assertNotIn("notes", detail)
        self.assertNotIn(FAKE_PHONE, term.text())
        self.assertIn("demo účet      není potřeba", term.text())
        bad = Prompts("Jan", "Novák", secrets=["1", "2", "3"])
        self.assertEqual(self.review(FakeAsc(), bad, texts, {"first": None, "last": None, "phone": None}), 1)

    def test_review_stops_before_any_question_when_asc_is_not_ready(self):
        for api, expect in [(FakeAsc(group=None), "'Pilot' neexistuje"),
                            (FakeAsc(internal=True), "je interní"),
                            (FakeAsc(processing="PROCESSING"), "je PROCESSING"),
                            (FakeAsc(external="MISSING_EXPORT_COMPLIANCE"), "nejde odeslat"),
                            (FakeAsc(external="BETA_REJECTED"), "nejde odeslat")]:
            term = Prompts()   # any question would fail on an empty script
            self.assertEqual(self.review(api, term), 1)
            self.assertEqual(api.writes(), [])
            self.assertIn(expect, term.text())
            self.assertNotIn(FAKE_PHONE, term.text())   # the stored phone is reported by field name only

    def test_review_does_not_submit_a_build_twice(self):
        api, term = FakeAsc(external="WAITING_FOR_BETA_REVIEW", in_group=True), Prompts()
        self.assertEqual(self.review(api, term), 0)
        self.assertEqual(api.writes(), [])
        api, term = FakeAsc(external="BETA_APPROVED"), Prompts("ano")
        self.assertEqual(self.review(api, term), 0)
        self.assertEqual(api.writes(), [("POST", "betaGroups/G1/relationships/builds")])

    def test_review_reports_a_failed_step_by_code_only(self):
        api = FakeAsc(fail_on=("POST", "betaAppReviewSubmissions"))
        term = Prompts("demo@example.com", "ano", secrets=[FAKE_PASSWORD])
        with self.assertRaises(testflight.ApiError):
            self.review(api, term)
        self.assertNotIn(("POST", "betaGroups/G1/relationships/builds"), api.writes())

    def test_api_client_hides_rejected_values_and_accepts_empty_bodies(self):
        import urllib.error
        err = urllib.error.HTTPError("https://x", 409, "Conflict", {}, io.BytesIO(json.dumps({"errors": [{
            "code": "ENTITY_ERROR.ATTRIBUTE.INVALID", "detail": f"'{FAKE_PHONE}' is not a phone number",
            "source": {"pointer": "/data/attributes/contactPhone"}}]}).encode()))
        self.addCleanup(err.close)
        api = testflight.Api({"Authorization": "Bearer x"})
        with mock.patch("urllib.request.urlopen", side_effect=err):
            with self.assertRaises(testflight.ApiError) as ctx:
                api.call("PATCH", "betaAppReviewDetails/A1", body={"data": {}})
        self.assertIn("HTTP 409 ENTITY_ERROR.ATTRIBUTE.INVALID /data/attributes/contactPhone", str(ctx.exception))
        self.assertNotIn(FAKE_PHONE, str(ctx.exception))
        with mock.patch("urllib.request.urlopen", return_value=io.BytesIO(b"")) as opened:
            self.assertEqual(api.call("POST", "betaGroups/G1/relationships/builds", body={"data": []}), {})
        self.assertEqual(opened.call_args[0][0].full_url,
                         "https://api.appstoreconnect.apple.com/v1/betaGroups/G1/relationships/builds")
        with mock.patch("urllib.request.urlopen", side_effect=OSError("down")):
            with self.assertRaises(testflight.ApiError):
                api.call("GET", "apps")

    def cli(self, *argv, api=None, tty=False):
        buf = io.StringIO()
        stdin = mock.Mock()
        stdin.isatty.return_value = tty
        with mock.patch.object(testflight, "connect", return_value=(api, None if api else "bez klíče")), \
                mock.patch.object(sys, "stdin", stdin), redirect_stdout(buf), \
                mock.patch.object(sys, "stderr", io.StringIO()):
            rc = distctl.main(list(argv))
        return rc, buf.getvalue()

    def test_cli_dry_run_reads_only_and_says_what_is_missing(self):
        rc, out = self.cli("beta", "group", "megajob")
        self.assertEqual(rc, 0)
        self.assertIn("dry run", out)
        api = FakeAsc()
        rc, out = self.cli("beta", "review", "megajob", api=api)
        self.assertEqual(rc, 1)
        self.assertIn("checkout appky nenalezen", out)
        self.assertIn("přihlášení demo účtu", out)
        self.assertIn("chyb: 1", out)
        repo = Path(self.tmp.name) / "MegaJob"
        (repo / "store").mkdir(parents=True)
        (repo / "store/beta.json").write_text(json.dumps(beta_texts()))
        self.notes.write_text(f"- {testflight.CONTACT_LABEL}: Jan Novák, {FAKE_PHONE}\n")
        rc, out = self.cli("beta", "review", "megajob", api=api)
        self.assertEqual(rc, 0, out)
        self.assertIn("jméno a telefon z privátních poznámek", out)
        self.assertIn("0.1.0 (5) VALID, READY_FOR_BETA_SUBMISSION", out)
        self.assertIn("vyplněno: contactPhone", out)
        self.assertIn("připraveno k odeslání", out)
        self.assertNotIn(FAKE_PHONE, out)
        self.assertEqual(api.writes(), [])
        rc, out = self.cli("beta", "review", "megajob")          # machine without ASC keys
        self.assertEqual(rc, 0)
        self.assertIn("stav v App Store Connect neověřen", out)

    def test_cli_apply_needs_a_terminal_texts_and_keys(self):
        api = FakeAsc()
        self.assertEqual(self.cli("beta", "review", "megajob", "--apply", api=api)[0], 2)   # no terminal
        rc, out = self.cli("beta", "review", "megajob", "--apply", api=api, tty=True)       # no texts file
        self.assertEqual(rc, 1)
        self.assertIn("neodesláno", out)
        self.assertEqual(api.calls, [])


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
        self.assertEqual(text.count("dart_defines: ${{ vars.DART_DEFINES }}"), 2)

    def test_reusable_takes_dart_defines(self):
        for name in ("release-ios.yml", "release-android.yml"):
            text = (ROOT / ".github/workflows" / name).read_text()
            self.assertIn("dart_defines:", text)
            self.assertIn("DART_DEFINES: ${{ inputs.dart_defines }}", text)
            self.assertNotIn("vars.DART_DEFINES", text)

    def test_ci_skips_missing_tests(self):
        self.assertIn("if [ -d test ]", (ROOT / "workflows/ci.yml").read_text())


if __name__ == "__main__":
    unittest.main()


class BootstrapTest(unittest.TestCase):
    """distctl bootstrap-machine with a fake `bw`; no vault, no network."""

    def setUp(self):
        from dctl import bootstrap
        self.b = bootstrap
        self.items = [
            {"id": "i1", "attachments": [{"id": "a1", "fileName": "AuthKey_AAA111.p8"},
                                         {"id": "a2", "fileName": "notes.txt"}]},
            {"id": "i2", "attachments": [{"id": "a3", "fileName": "AuthKey_BBB222_CI.p8"}]},
            {"id": "i3", "attachments": None},
        ]

    def fake_run(self, calls):
        items = self.items

        def run(cmd, capture_output=True, text=True):
            calls.append(cmd)
            out = ""
            if cmd[1:3] == ["list", "items"]:
                out = json.dumps(items)
            elif cmd[1:3] == ["get", "attachment"]:
                Path(cmd[cmd.index("--output") + 1]).write_text("k")
            return types.SimpleNamespace(returncode=0, stdout=out, stderr="")
        return run

    def test_vault_keys_filters_names(self):
        names = [n for n, _, _ in self.b.vault_keys(self.items)]
        self.assertEqual(names, ["AuthKey_AAA111.p8", "AuthKey_BBB222_CI.p8"])

    def test_dry_run_downloads_nothing(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ, {"BW_SESSION": "x"}):
            calls = []
            args = types.SimpleNamespace(apply=False, force=False)
            core = types.SimpleNamespace(Fail=RuntimeError)
            with redirect_stdout(io.StringIO()):
                self.assertEqual(self.b.cmd_bootstrap(args, core, self.fake_run(calls), Path(d)), 0)
            self.assertFalse(any(c[1] == "get" for c in calls))
            self.assertEqual(list(Path(d).iterdir()), [])

    def test_apply_writes_600_and_skips_existing(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ, {"BW_SESSION": "x"}):
            Path(d, "AuthKey_AAA111.p8").write_text("old")
            calls = []
            args = types.SimpleNamespace(apply=True, force=False)
            core = types.SimpleNamespace(Fail=RuntimeError)
            with redirect_stdout(io.StringIO()):
                self.b.cmd_bootstrap(args, core, self.fake_run(calls), Path(d))
            self.assertEqual(Path(d, "AuthKey_AAA111.p8").read_text(), "old")
            new = Path(d, "AuthKey_BBB222_CI.p8")
            self.assertTrue(new.is_file())
            self.assertEqual(new.stat().st_mode & 0o777, 0o600)
            self.assertFalse(any(p.name.endswith(".part") for p in Path(d).iterdir()))

    def test_needs_session(self):
        env = {k: v for k, v in os.environ.items() if k != "BW_SESSION"}
        with mock.patch.dict(os.environ, env, clear=True):
            with self.assertRaises(RuntimeError):
                self.b.cmd_bootstrap(types.SimpleNamespace(apply=False, force=False),
                                     types.SimpleNamespace(Fail=RuntimeError), self.fake_run([]))
