"""distctl forms <slug>: store declarations from the registry profile.

Source of the answers: DevConventions shared/stores/formulare.md (owner approves it once, R3).
The table below mirrors it; change both together.
"""
from __future__ import annotations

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


def answers(app: dict) -> list[tuple[str, str]]:
    profile = app.get("profile") or "app"
    kids = profile == "kids"
    telemetry = bool(app.get("telemetry")) and not kids
    repo = (app.get("repo") or "lioilsources/<Repo>").split("/")[-1]
    return [
        ("App Privacy / Data safety", TELEMETRY if telemetry else NO_DATA),
        ("Reklamy", "ne"),
        ("Sledování (ATT)", "ne"),
        ("Šifrování (ITSAppUsesNonExemptEncryption)", "ne" + (" (jen HTTPS)" if telemetry else "")),
        ("Cílová skupina (Play)", "podle appky, ≤12 → program Families" if kids else "13+ / 18+ podle obsahu"),
        ("Kids kategorie (ASC)", "ano, věkové pásmo podle appky" if kids else "ne"),
        ("Věkové hodnocení / IARC", "násilí žádné, uživatelský obsah ne, chat ne"
         + (", nákupy ano" if app.get("iap") else ", nákupy ne")),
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
    print(f"# Formuláře: {app['name']} (profil {app.get('profile') or 'app'})")
    for q, a in answers(app):
        print(f"  {q:<48} {a}")
    print("\n## Přes API")
    for r in api_plan(app):
        print("  " + r.line())
    print("\n## V Chromu (session podle tohoto seznamu, R3)")
    for i, line in enumerate(CHROME, 1):
        print(f"  {i}. {line}")
    return 0


def register(sub, core) -> dict:
    p = sub.add_parser("forms", help="odpovědi do formulářů obchodů podle profilu")
    p.add_argument("slug")
    return {"forms": lambda a: cmd_forms(a, core)}
