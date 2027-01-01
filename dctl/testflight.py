"""distctl beta group|review <slug>: TestFlight external testers (pilot customers).

Internal group Alfa covers people in our App Store Connect team. People from a pilot company
are external testers: they need an external group, and the first build sent to it goes
through Beta App Review. That review is not a store release; the owner approved it once
for pilots (2026-12-19).

`beta review` without --apply only reads and says what is missing. With --apply it runs in
the owner's terminal: it asks for the demo account sign-in (password without echo), shows
a summary without secrets, waits for "ano", then fills Test Information, submits the build
and adds it to the group. The contact phone and the demo sign-in are never written to a
file, printed or put into an error message.
"""
from __future__ import annotations

import getpass
import json
import os
import re
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from . import common
from .common import Req
from .store import ASC_LOCALE

DEFAULT_GROUP = "Pilot"
CONTACT_EMAIL = "business@olin.now"

# Texts for Test Information live in the app repo; nothing secret belongs there.
BETA_FILE = "store/beta.json"
TEXT_KEYS = {"group", "sign_in_required", "review_notes", "description", "what_to_test"}
TEXT_LIMIT = 4000

# Private source of the review contact (owner's notes outside any public repo).
CONTACT_LABEL = "Kontakt pro App Review a Beta App Review"
PHONE_RE = re.compile(r"\+\d[\d \u00a0]{7,}\d")
EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
NAME_RE = re.compile(r"[^\W\d_]+(?:[.'-][^\W\d_]+)*\.?")

# externalBuildState: the build already went to review, or it can go now.
SUBMITTED = {"WAITING_FOR_BETA_REVIEW", "IN_BETA_REVIEW", "BETA_APPROVED", "READY_FOR_BETA_TESTING",
             "IN_BETA_TESTING"}
READY = "READY_FOR_BETA_SUBMISSION"


class ApiError(Exception):
    """An ASC API failure. Carries Apple's error codes and field pointers, never sent values."""


class Api:
    """Thin App Store Connect client: JSON in and out, empty response bodies allowed."""

    def __init__(self, headers: dict):
        self.h = headers

    def call(self, method: str, path: str, query: dict | None = None, body: dict | None = None) -> dict:
        url = f"{common.ASC_API}/v1/{path}" + (f"?{urllib.parse.urlencode(query)}" if query else "")
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(url, data=data, method=method, headers=self.h)
        try:
            raw = urllib.request.urlopen(req, timeout=60).read()
        except urllib.error.HTTPError as e:
            what = []
            try:  # Apple's "detail" can quote the value it rejected; code and pointer cannot
                for x in json.load(e).get("errors", []):
                    what.append(" ".join(filter(None, [x.get("code"), (x.get("source") or {}).get("pointer")])))
            except Exception:
                pass
            raise ApiError(f"ASC {method} {path}: HTTP {e.code} {'; '.join(what)}".rstrip()) from None
        except OSError as e:
            raise ApiError(f"ASC {method} {path}: spojení selhalo ({type(e).__name__})") from None
        return json.loads(raw) if raw else {}


def connect():
    """(api, None), or (None, reason) when this machine cannot sign ASC requests."""
    try:
        _, asc = common.asc_client()
    except RuntimeError as e:
        return None, str(e)
    except (OSError, subprocess.CalledProcessError):
        return None, "ASC klíč (.p8) nejde načíst"   # the exception text would name the key file
    return Api(asc.h), None


# ── group ───────────────────────────────────────────────────────────────────

def group_plan(app: dict, name: str = DEFAULT_GROUP) -> list[Req]:
    """Create the external group unless one of that name exists. No public link, no testers:
    testers are added by e-mail later, by the owner or on his word."""
    bid = app["bundle_id"]
    return [
        Req("asc", "GET", f"/v1/apps?filter[bundleId]={bid}", save={"appId": "data.0.id"}),
        Req("asc", "GET", "/v1/apps/{appId}/betaGroups?limit=200",
            note=f"existuje-li skupina '{name}', další krok přeskočit"),
        Req("asc", "POST", "/v1/betaGroups", {"data": {
            "type": "betaGroups",
            "attributes": {"name": name, "isInternalGroup": False, "publicLinkEnabled": False,
                           "feedbackEnabled": True},
            "relationships": {"app": {"data": {"type": "apps", "id": "{appId}"}}}}}),
    ]


def apply_group(app: dict, name: str) -> int:  # pragma: no cover - real ASC API
    prov, asc = common.asc_client()
    apps = asc.call("GET", "apps", {"filter[bundleId]": app["bundle_id"]}).get("data", [])
    if not apps:
        print("záznam appky v App Store Connect chybí")
        return 3
    app_id = apps[0]["id"]
    groups = asc.call("GET", f"apps/{app_id}/betaGroups", {"limit": "200"}).get("data", [])
    if any(g["attributes"].get("name") == name for g in groups):
        print(f"skupina {name} už existuje")
        return 0
    asc.call("POST", "betaGroups", body={"data": {
        "type": "betaGroups",
        "attributes": {"name": name, "isInternalGroup": False, "publicLinkEnabled": False,
                       "feedbackEnabled": True},
        "relationships": {"app": {"data": {"type": "apps", "id": app_id}}}}})
    print(f"skupina {name} založena (externí, bez veřejného odkazu, bez testerů)")
    return 0


# ── review: inputs ──────────────────────────────────────────────────────────

def load_texts(root: Path | None, app: dict) -> tuple[dict | None, list[str]]:
    """store/beta.json from the app checkout → (texts, problems)."""
    if root is None:
        return None, ["checkout appky nenalezen (zadej --path)"]
    f = next((p for p in (root / (app.get("dir") or ".") / BETA_FILE, root / BETA_FILE) if p.is_file()), None)
    if f is None:
        return None, [f"chybí {BETA_FILE} v repu appky (formát: README Distribution, „beta review“)"]
    try:
        data = json.loads(f.read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        return None, [f"{BETA_FILE}: neplatný JSON ({e.msg})"]
    if not isinstance(data, dict):
        return None, [f"{BETA_FILE}: čekám objekt"]
    errs = [f"{BETA_FILE}: neznámé pole '{k}' (přihlášení ani kontakt do repa nepatří)"
            for k in data if k not in TEXT_KEYS]
    if not isinstance(data.get("sign_in_required", False), bool):
        errs.append(f"{BETA_FILE}: sign_in_required je true nebo false")
    if "group" in data and not (isinstance(data["group"], str) and data["group"].strip()):
        errs.append(f"{BETA_FILE}: group je název skupiny")
    notes = data.get("review_notes", "")
    if not isinstance(notes, str):
        errs.append(f"{BETA_FILE}: review_notes je text")
        notes = ""
    if data.get("sign_in_required") is True and not notes.strip():
        errs.append(f"{BETA_FILE}: sign_in_required chce review_notes (jak se recenzent přihlásí)")
    texts = [("review_notes", notes)]
    for key in ("description", "what_to_test"):
        val = data.get(key)
        if not isinstance(val, dict) or not val:
            errs.append(f"{BETA_FILE}: {key} je objekt jazyk → text, aspoň 'en'")
            continue
        if "en" not in val:
            errs.append(f"{BETA_FILE}: {key} nemá 'en'")
        for lang, text in val.items():
            if lang not in ASC_LOCALE:
                errs.append(f"{BETA_FILE}: {key}.{lang}: neznámý jazyk")
            elif not isinstance(text, str) or not text.strip():
                errs.append(f"{BETA_FILE}: {key}.{lang} je prázdné")
            else:
                texts.append((f"{key}.{lang}", text))
    for name, text in texts:
        if len(text) > TEXT_LIMIT:
            errs.append(f"{BETA_FILE}: {name} má {len(text)} znaků, limit {TEXT_LIMIT}")
        if PHONE_RE.search(text):
            errs.append(f"{BETA_FILE}: {name} obsahuje telefonní číslo; do repa nepatří")
    return (None, errs) if errs else (data, [])


def contact_file() -> Path:
    return Path(os.environ.get("DISTCTL_CONTACT_FILE") or Path.home() / ".claude/shared/stores/formulare.md")


def read_contact(path: Path | None = None) -> dict:
    """Review contact from the private notes: {first, last, phone}; a missing part is None and
    gets asked for. The line is found by its label; the name is the first run of two or more
    capitalised words after it. The e-mail is always the public contact, never read from here."""
    out = {"first": None, "last": None, "phone": None}
    try:
        lines = (path or contact_file()).read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeDecodeError):
        return out
    line = next((l for l in lines if CONTACT_LABEL.lower() in l.lower()), None)
    if line is None:
        return out
    rest = re.sub(r"<!--.*?-->", "", line[line.lower().index(CONTACT_LABEL.lower()) + len(CONTACT_LABEL):])
    phone = PHONE_RE.search(rest)
    if phone:
        out["phone"] = phone.group(0)
        rest = rest.replace(phone.group(0), " | ")
    rest = EMAIL_RE.sub(" | ", rest)
    for chunk in re.split(r"[|,;:()]", rest.replace("`", " ").replace("*", " ")):
        run: list[str] = []
        for word in chunk.split() + [""]:
            if word[:1].isupper() and NAME_RE.fullmatch(word):
                run.append(word)
                continue
            if len(run) >= 2:
                break
            run = []
        if len(run) >= 2:
            out["first"], out["last"] = run[0], " ".join(run[1:])
            break
    return out


def e164(phone: str) -> str:
    return re.sub(r"[\s\u00a0]", "", phone)


def mask(value: str, keep: int = 2) -> str:
    """Last characters only, for the summary on screen."""
    return "…" + value[-keep:] if len(value) > keep * 2 else "…"


# ── review: state in App Store Connect (read only) ──────────────────────────

def asc_state(api, app: dict, group: str, build_no: str | None = None) -> dict:
    """Everything the review step needs to know, gathered with GET requests only."""
    apps = api.call("GET", "apps", {"filter[bundleId]": app["bundle_id"]}).get("data", [])
    if not apps:
        return {"app_id": None}
    app_id = apps[0]["id"]
    st: dict = {"app_id": app_id, "group_id": None, "group_internal": None, "group_has_build": False,
                "build": None, "build_locs": {}}
    for g in api.call("GET", f"apps/{app_id}/betaGroups", {"limit": "200"}).get("data", []):
        if g["attributes"].get("name") == group:
            st["group_id"], st["group_internal"] = g["id"], bool(g["attributes"].get("isInternalGroup"))
    query = {"filter[app]": app_id, "sort": "-uploadedDate", "limit": "1",
             "include": "preReleaseVersion,buildBetaDetail"}
    if build_no:
        query["filter[version]"] = build_no
    r = api.call("GET", "builds", query)
    inc = {(i["type"], i["id"]): i.get("attributes", {}) for i in r.get("included", [])}
    for b in r.get("data", [])[:1]:
        rel = b.get("relationships", {})
        pv = (rel.get("preReleaseVersion", {}).get("data") or {}).get("id")
        bd = (rel.get("buildBetaDetail", {}).get("data") or {}).get("id")
        a = b.get("attributes", {})
        st["build"] = {"id": b["id"], "number": a.get("version"), "processing": a.get("processingState"),
                       "expired": bool(a.get("expired")),
                       "version": inc.get(("preReleaseVersions", pv), {}).get("version"),
                       "external": inc.get(("buildBetaDetails", bd), {}).get("externalBuildState")}
    detail = api.call("GET", f"apps/{app_id}/betaAppReviewDetail").get("data") or {}
    st["detail_id"] = detail.get("id") or app_id
    st["detail_set"] = sorted(k for k, v in (detail.get("attributes") or {}).items()
                              if v and k != "demoAccountRequired")   # field names only, never values
    st["app_locs"] = {x["attributes"].get("locale"): x["id"]
                      for x in api.call("GET", f"apps/{app_id}/betaAppLocalizations").get("data", [])}
    if st["build"]:
        st["build_locs"] = {x["attributes"].get("locale"): x["id"] for x in api.call(
            "GET", f"builds/{st['build']['id']}/betaBuildLocalizations").get("data", [])}
        if st["group_id"]:
            in_group = api.call("GET", f"betaGroups/{st['group_id']}/builds", {"limit": "200"}).get("data", [])
            st["group_has_build"] = any(x["id"] == st["build"]["id"] for x in in_group)
    return st


def build_label(b: dict) -> str:
    return f"{b.get('version') or '?'} ({b.get('number') or '?'})"


def state_findings(st: dict, group: str) -> list[tuple[str, str, str]]:
    """(level, check, detail) for what App Store Connect says; 'error' blocks the submission."""
    if not st.get("app_id"):
        return [("error", "záznam appky", "appka v App Store Connect není")]
    out = []
    if not st["group_id"]:
        out.append(("error", "skupina", f"'{group}' neexistuje; distctl beta group <appka> --name {group} --apply"))
    elif st["group_internal"]:
        out.append(("error", "skupina", f"'{group}' je interní; recenze je jen pro externí skupinu"))
    else:
        out.append(("ok", "skupina", f"{group} (externí)"))
    b = st["build"]
    if not b:
        out.append(("error", "build", "v TestFlightu žádný není; nejdřív tag -alpha.N"))
    elif b["expired"] or b["processing"] != "VALID":
        out.append(("error", "build", f"{build_label(b)} je {'expirovaný' if b['expired'] else b['processing']}"))
    elif b["external"] in SUBMITTED:
        out.append(("ok", "build", f"{build_label(b)} už je v recenzi nebo po ní ({b['external']})"))
    elif b["external"] != READY:
        out.append(("error", "build", f"{build_label(b)} nejde odeslat ({b['external']})"))
    else:
        out.append(("ok", "build", f"{build_label(b)} {b['processing']}, {b['external']}"))
    out.append(("info", "test information", "vyplněno: " + ", ".join(st["detail_set"]) if st.get("detail_set")
                else "prázdné; vyplní --apply"))
    return out


# ── review: writes ──────────────────────────────────────────────────────────

def privacy_url(app: dict) -> str:
    return f"https://lioilsources.github.io/{(app.get('repo') or 'lioilsources/<Repo>').split('/')[-1]}/privacy.html"


def add_to_group(api, st: dict) -> None:
    api.call("POST", f"betaGroups/{st['group_id']}/relationships/builds",
             body={"data": [{"type": "builds", "id": st["build"]["id"]}]})


def submit(api, app: dict, st: dict, texts: dict, contact: dict, demo: dict | None, out=print) -> None:
    """Fill Test Information, submit the build, add it to the group. Prints step names only."""
    attrs = {"contactFirstName": contact["first"], "contactLastName": contact["last"],
             "contactPhone": e164(contact["phone"]), "contactEmail": CONTACT_EMAIL,
             "demoAccountRequired": demo is not None}
    if demo is not None:
        attrs.update(demoAccountName=demo["name"], demoAccountPassword=demo["password"])
    if texts.get("review_notes", "").strip():
        attrs["notes"] = texts["review_notes"]
    api.call("PATCH", f"betaAppReviewDetails/{st['detail_id']}", body={"data": {
        "type": "betaAppReviewDetails", "id": st["detail_id"], "attributes": attrs}})
    out("  ok    kontakt, přihlášení a poznámky pro recenzenta")
    for lang, text in texts["description"].items():
        loc = ASC_LOCALE[lang]
        a = {"description": text, "feedbackEmail": CONTACT_EMAIL, "privacyPolicyUrl": privacy_url(app)}
        if loc in st["app_locs"]:
            api.call("PATCH", f"betaAppLocalizations/{st['app_locs'][loc]}", body={"data": {
                "type": "betaAppLocalizations", "id": st["app_locs"][loc], "attributes": a}})
        else:
            api.call("POST", "betaAppLocalizations", body={"data": {
                "type": "betaAppLocalizations", "attributes": {"locale": loc, **a},
                "relationships": {"app": {"data": {"type": "apps", "id": st["app_id"]}}}}})
        out(f"  ok    popis pro testery ({loc})")
    build_id = st["build"]["id"]
    for lang, text in texts["what_to_test"].items():
        loc = ASC_LOCALE[lang]
        if loc in st["build_locs"]:
            api.call("PATCH", f"betaBuildLocalizations/{st['build_locs'][loc]}", body={"data": {
                "type": "betaBuildLocalizations", "id": st["build_locs"][loc], "attributes": {"whatsNew": text}}})
        else:
            api.call("POST", "betaBuildLocalizations", body={"data": {
                "type": "betaBuildLocalizations", "attributes": {"locale": loc, "whatsNew": text},
                "relationships": {"build": {"data": {"type": "builds", "id": build_id}}}}})
        out(f"  ok    co testovat ({loc})")
    api.call("POST", "betaAppReviewSubmissions", body={"data": {
        "type": "betaAppReviewSubmissions",
        "relationships": {"build": {"data": {"type": "builds", "id": build_id}}}}})
    out("  ok    odesláno do Beta App Review")
    if not st["group_has_build"]:
        add_to_group(api, st)
    out("  ok    build přiřazený ke skupině")


def ask_contact(contact: dict, ask, ask_secret) -> dict | None:
    """Fill the parts the private notes did not give; the phone is typed without echo."""
    c = dict(contact)
    if not c["first"]:
        c["first"] = ask("Kontakt pro recenzi, jméno: ").strip()
    if not c["last"]:
        c["last"] = ask("Kontakt pro recenzi, příjmení: ").strip()
    for _ in range(3):
        if c["phone"] and PHONE_RE.fullmatch(c["phone"].strip()):
            break
        c["phone"] = ask_secret("Kontakt pro recenzi, telefon ve tvaru +420… (nezobrazí se): ")
    ok = c["first"] and c["last"] and c["phone"] and PHONE_RE.fullmatch(c["phone"].strip())
    return c if ok else None


def run_review(app: dict, texts: dict, group: str, api, contact: dict, ask=input,
               ask_secret=getpass.getpass, out=print, build_no: str | None = None) -> int:
    """The --apply path. Reads state, asks, shows a summary without secrets, then writes.
    Nothing is written to App Store Connect before the answer "ano"."""
    st = asc_state(api, app, group, build_no)
    rows = state_findings(st, group)
    for lvl, check, detail in rows:
        out(f"  {lvl:<5} {check:<18} {detail}")
    if any(lvl == "error" for lvl, _, _ in rows):
        out("neodesláno: oprav chyby výše")
        return 1
    label = build_label(st["build"])
    if st["build"]["external"] in SUBMITTED:
        if st["group_has_build"]:
            out("nic k odeslání: build už recenzí prochází nebo prošel a ve skupině je")
            return 0
        if ask(f"Build {label} už recenzí prochází nebo prošel. Přiřadit ke skupině {group}? Napiš ano: "
               ).strip().lower() != "ano":
            out("nic se nezapsalo")
            return 1
        add_to_group(api, st)
        out("  ok    build přiřazený ke skupině")
        return 0
    contact = ask_contact(contact, ask, ask_secret)
    if contact is None:
        out("neodesláno: chybí jméno, příjmení nebo telefon v mezinárodním tvaru")
        return 1
    demo = None
    if texts.get("sign_in_required"):
        demo = {"name": ask("Demo účet pro recenzenta, přihlašovací jméno: ").strip(),
                "password": ask_secret("Demo účet pro recenzenta, heslo nebo kód (nezobrazí se): ")}
        if not demo["name"] or not demo["password"]:
            out("neodesláno: demo účet nemá jméno nebo heslo")
            return 1
    out("")
    out(f"Souhrn: {app['name']}, build {label} → skupina {group}")
    out(f"  kontakt        {contact['first']} {contact['last']}, {CONTACT_EMAIL}, "
        f"telefon {mask(e164(contact['phone']))}")
    out("  demo účet      " + (f"jméno {mask(demo['name'])}, heslo zadáno" if demo else "není potřeba"))
    out(f"  poznámky       {len(texts.get('review_notes', ''))} znaků")
    out("  popis          " + ", ".join(ASC_LOCALE[l] for l in texts["description"]))
    out("  co testovat    " + ", ".join(ASC_LOCALE[l] for l in texts["what_to_test"]))
    out(f"  privacy        {privacy_url(app)}")
    if ask("Odeslat do Beta App Review? Napiš ano: ").strip().lower() != "ano":
        out("neodesláno: do App Store Connect se nic nezapsalo")
        return 1
    submit(api, app, st, texts, contact, demo, out)
    out("Apple obvykle odpoví do dne. Testery přidej do skupiny v App Store Connect → TestFlight.")
    return 0


# ── cli ─────────────────────────────────────────────────────────────────────

def cmd_review(args, core, app: dict) -> int:
    if args.apply and not sys.stdin.isatty():
        raise core.Fail("beta review --apply chce terminál: ptá se na přihlášení demo účtu a na potvrzení")
    texts, problems = load_texts(core.app_checkout(app, args.path), app)
    group = args.name or (texts or {}).get("group") or DEFAULT_GROUP
    print(f"# Beta App Review: {app['name']} (skupina {group})")
    for p in problems:
        print(f"  error {'texty':<18} {p}")
    if texts:
        langs = sorted(set(texts["description"]) | set(texts["what_to_test"]))
        print(f"  ok    {'texty':<18} {BETA_FILE}: {', '.join(langs)}"
              + (", recenzent se přihlašuje" if texts.get("sign_in_required") else ""))
    contact = {"first": None, "last": None, "phone": None} if args.ask_contact else read_contact()
    known = all(contact.values())
    print(f"  ok    {'kontakt':<18} jméno a telefon z privátních poznámek" if known
          else f"  info  {'kontakt':<18} v privátních poznámkách není celý; --apply se zeptá")
    api, why = connect()
    if api is None:
        print(f"  {'error' if args.apply else 'warn':<5} {'app store connect':<18} {why}")
    if args.apply:
        if problems or api is None:
            print("neodesláno: oprav chyby výše")
            return 1
        try:
            return run_review(app, texts, group, api, contact, build_no=args.build)
        except ApiError as e:
            print(f"nedokončeno: {e}")
            print("spusť příkaz znovu; hotové kroky se jen přepíšou stejnými hodnotami")
            return 1
    errors = len(problems)
    if api is not None:
        try:
            rows = state_findings(asc_state(api, app, group, args.build), group)
        except ApiError as e:
            rows = [("error", "app store connect", str(e))]
        for lvl, check, detail in rows:
            print(f"  {lvl:<5} {check:<18} {detail}")
        errors += sum(1 for lvl, _, _ in rows if lvl == "error")
    asks = [] if known else ["kontakt (jméno, příjmení; telefon bez echa)"]
    if texts is None or texts.get("sign_in_required"):
        asks.append("přihlášení demo účtu (jméno; heslo bez echa)")
    print("--apply se zeptá na: " + "; ".join(asks + ["potvrzení „ano“ po souhrnu"]))
    verdict = f"chyb: {errors}" if errors else ("připraveno k odeslání" if api is not None
                                                 else "stav v App Store Connect neověřen")
    print(f"jen čtení, nic se nezapsalo; {verdict}")
    return 1 if errors else 0


def cmd_beta(args, core) -> int:
    app = core.find_app(core.load_registry(), args.slug)
    if not app.get("bundle_id"):
        raise core.Fail("v registru chybí bundle_id")
    if args.action == "review":
        return cmd_review(args, core, app)
    name = args.name or DEFAULT_GROUP
    if args.apply:
        return apply_group(app, name)
    common.print_plan(group_plan(app, name))
    return 0


def register(sub, core) -> dict:
    p = sub.add_parser("beta", help="TestFlight externí skupina (pilot) a Beta App Review")
    p.add_argument("action", choices=["group", "review"])
    p.add_argument("slug")
    p.add_argument("--name", help="název externí skupiny (výchozí: group ze store/beta.json, jinak Pilot)")
    p.add_argument("--build", help="review: číslo buildu (výchozí poslední nahraný)")
    p.add_argument("--path", help="review: checkout repa appky (jinak DEV_ROOT/<repo>)")
    p.add_argument("--ask-contact", action="store_true", help="review: kontakt nečti z poznámek, zeptej se")
    p.add_argument("--apply", action="store_true")
    return {"beta": lambda a: cmd_beta(a, core)}
