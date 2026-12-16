"""distctl forms <slug>: store declarations from the registry profile.

Source of the answers: DevConventions shared/stores/formulare.md (owner approves it once, R3).
The table below mirrors it; change both together.
"""
from __future__ import annotations

import json
from pathlib import Path

from .common import Req

NO_DATA = "Data Not Collected"
TELEMETRY = ("Usage Data + Diagnostics, nepropojené s identitou, nesledování, "
             "šifrováno při přenosu, nejde smazat (anonymní)")

# ASC ageRatingDeclaration: all content descriptors NONE / false for our apps.
# ⚠ attribute names change between API versions; check against the current ASC API docs.
AGE_NONE = ["alcoholTobaccoOrDrugUseOrReferences", "contests", "gamblingSimulated",
            "horrorOrFearThemes", "matureOrSuggestiveThemes", "medicalOrTreatmentInformation",
            "profanityOrCrudeHumor", "sexualContentGraphicAndNudity", "sexualContentOrNudity",
            "violenceCartoonOrFantasy", "violenceRealistic", "violenceRealisticProlongedGraphicOrSadistic"]
AGE_FALSE = ["gambling", "unrestrictedWebAccess", "lootBox"]


# store/forms.json data_collected type → store label (App Privacy / Data safety).
DATA_TYPES = {
    "photos": "Photos or Videos",
    "face": "Biometric data / face (Sensitive Info)",
    "biometric": "Biometric data / face (Sensitive Info)",
    "user_content": "User Content (Other User Content)",
    "audio": "Audio Data",
    "email": "Contact Info (Email Address)",
    "location": "Location",
    "contacts": "Contacts",
    "purchases": "Purchases",
    "diagnostics": "Diagnostics",
}
UGC_TYPES = {"photos", "face", "biometric", "user_content", "audio"}
FILL_IN = "doplň data_collected do store/forms.json (seznam typů, [] = nic); bez něj se nic netvrdí"


def load_forms(root: Path | None, app: dict) -> dict:
    """store/forms.json from the app checkout ({} when there is none)."""
    if root is None:
        return {}
    for f in (root / (app.get("dir") or ".") / "store/forms.json", root / "store/forms.json"):
        if f.is_file():
            try:
                return json.loads(f.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                return {}
    return {}


def privacy_answer(collected, telemetry: bool) -> str:
    if collected is None:
        return FILL_IN
    labels = [DATA_TYPES.get(t, t) for t in collected]
    if telemetry:
        labels.append(TELEMETRY)
    if not labels:
        return NO_DATA
    linked = "propojené s účtem/zařízením kvůli funkci appky" if set(collected) & UGC_TYPES else "nepropojené"
    return "; ".join(labels) + f" (účel App Functionality, {linked}, nesledování, šifrováno při přenosu)"


def min_age(forms: dict) -> int | None:
    """forms.min_age wins; face data (photos of faces, biometrics) means 18+ (owner, 2026-12-16)."""
    if isinstance(forms.get("min_age"), int):
        return forms["min_age"]
    if "face" in (forms.get("data_collected") or []):
        return 18
    return None


def answers(app: dict, forms: dict | None = None) -> list[tuple[str, str]]:
    forms = forms or {}
    profile = app.get("profile") or "app"
    kids = profile == "kids"
    telemetry = bool(app.get("telemetry")) and not kids
    repo = (app.get("repo") or "lioilsources/<Repo>").split("/")[-1]
    collected = forms.get("data_collected")
    ugc = collected is not None and bool(set(collected) & UGC_TYPES)
    age = None if kids else min_age(forms)
    audience = ("podle appky, ≤12 → program Families" if kids else
                f"jen {age}+ (všechny mladší skupiny vypnout)" if age else "13+ / 18+ podle obsahu")
    content = ("uživatelský obsah ano (nahrává fotky/obsah)" if ugc else
               "uživatelský obsah ne" if collected is not None else "uživatelský obsah: doplň data_collected")
    return [
        ("App Privacy / Data safety", privacy_answer(collected, telemetry)),
        ("Reklamy", "ne"),
        ("Sledování (ATT)", "ne"),
        ("Šifrování (ITSAppUsesNonExemptEncryption)", "ne" + (" (jen HTTPS)" if telemetry else "")),
        ("Cílová skupina (Play)", audience),
        ("Kids kategorie (ASC)", "ano, věkové pásmo podle appky" if kids else "ne"),
        ("Věkové hodnocení / IARC", f"násilí žádné, {content}, chat ne"
         + (", nákupy ano" if app.get("iap") else ", nákupy ne")
         + (f"; ASC věk {age}+ (Age Rating → override na nejvyšší pásmo)" if age else "")),
        ("Přístup pro review", "bez přihlášení"),
        ("Práva k obsahu", "vlastní nebo generovaný obsah, žádná cizí díla"),
        ("Kontakt", "business@olin.now"),
        ("Privacy URL", f"https://lioilsources.github.io/{repo}/privacy.html"),
        ("Zdravotní, finanční, vládní, zpravodajská appka", "ne"),
    ]


def api_plan(app: dict) -> list[Req]:
    bid = app.get("bundle_id") or "<bundle_id>"
    body = {"data": {"type": "ageRatingDeclarations", "id": "{ageId}", "attributes": {
        **{k: "NONE" for k in AGE_NONE}, **{k: False for k in AGE_FALSE},
        **({"kidsAgeBand": "<pásmo>"} if app.get("profile") == "kids" else {})}}}
    return [
        Req("asc", "GET", f"/v1/apps?filter[bundleId]={bid}", save={"appId": "data.0.id"}),
        Req("asc", "GET", "/v1/apps/{appId}/appInfos?include=ageRatingDeclaration",
            save={"ageId": "included.0.id"}),
        Req("asc", "PATCH", "/v1/ageRatingDeclarations/{ageId}", body, note="⚠ názvy atributů ověř"),
        Req("asc", "—", "App Privacy (appDataUsages)", note="⚠ veřejné API neověřeno; zatím v Chromu"),
    ]


CHROME = [
    "App Store Connect → App Privacy: štítky podle řádku „App Privacy“ výše, Publish.",
    "Play Console (účet „Ol1n“) → Obsah aplikace → Zásady ochrany soukromí: Privacy URL.",
    "Play Console → Obsah aplikace → Bezpečnost dat: podle řádku „App Privacy / Data safety“.",
    "Play Console → Obsah aplikace → Hodnocení obsahu (IARC): podle řádku „Věkové hodnocení“.",
    "Play Console → Obsah aplikace → Cílová skupina a obsah: podle řádku „Cílová skupina“.",
    "Play Console → Obsah aplikace → Reklamy: ne. Vládní, finanční, zdravotní, zpravodajská: ne.",
]


def cmd_forms(args, core) -> int:
    app = core.find_app(core.load_registry(), args.slug)
    if not app.get("profile"):
        print("  warn  v registru chybí profile; beru 'app'")
    root = core.app_checkout(app, getattr(args, "path", None))
    forms = load_forms(root, app)
    if root is None:
        print("  warn  checkout appky nenalezen (zadej --path); store/forms.json nečtu")
    elif forms.get("iap") is not None and bool(forms["iap"]) != bool(app.get("iap")):
        print(f"  warn  store/forms.json iap={forms['iap']}, registr iap={app.get('iap')}")
    print(f"# Formuláře: {app['name']} (profil {app.get('profile') or 'app'})")
    rows = answers(app, forms)
    for q, a in rows:
        print(f"  {q:<48} {a}")
    print("\n## Přes API")
    for r in api_plan(app):
        print("  " + r.line())
    print("\n## V Chromu (session podle tohoto seznamu, R3)")
    for i, line in enumerate(CHROME, 1):
        print(f"  {i}. {line}")
    return 1 if any(a == FILL_IN for _, a in rows) else 0


def register(sub, core) -> dict:
    p = sub.add_parser("forms", help="odpovědi do formulářů obchodů podle profilu")
    p.add_argument("slug")
    p.add_argument("--path", help="checkout repa appky (jinak DEV_ROOT/<repo>)")
    return {"forms": lambda a: cmd_forms(a, core)}
