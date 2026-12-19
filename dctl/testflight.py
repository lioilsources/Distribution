"""distctl beta group|review <slug>: TestFlight external testers (pilot customers).

Internal group Alfa covers people in our App Store Connect team. People from a pilot company
are external testers: they need an external group, and the first build sent to it goes
through Beta App Review. That review is not a store release; the owner approved it once
for pilots (2026-12-19).
"""
from __future__ import annotations

from . import common
from .common import Req

DEFAULT_GROUP = "Pilot"
CONTACT_EMAIL = "business@olin.now"

# What Beta App Review asks for before the first external build (never stored in the repo).
REVIEW_NEEDS = [
    "build nahraný v TestFlightu a zpracovaný (Release iOS z tagu -alpha.N)",
    "demo účet, na který se recenzent přihlásí bez pozvánky a SMS (jméno a heslo, nebo testovací číslo a kód)",
    f"kontakt pro recenzi: jméno, příjmení, telefon, e-mail {CONTACT_EMAIL}",
    "popis pro testery (Beta App Description) a co testovat (What to Test) v jazyce buildu",
    f"e-mail pro zpětnou vazbu {CONTACT_EMAIL}",
    "živá privacy stránka (https://lioilsources.github.io/<Repo>/privacy.html)",
    "šifrování: ITSAppUsesNonExemptEncryption=false v Info.plist (jinak se ptá u každého buildu)",
]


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


def review_plan(app: dict, name: str = DEFAULT_GROUP) -> list[Req]:
    """Requests that send one build to Beta App Review. Plan only: demo account and phone
    come from the owner and are typed at apply time, never written here."""
    bid = app["bundle_id"]
    repo = (app.get("repo") or "lioilsources/<Repo>").split("/")[-1]
    return [
        Req("asc", "GET", f"/v1/apps?filter[bundleId]={bid}", save={"appId": "data.0.id"}),
        Req("asc", "PATCH", "/v1/betaAppReviewDetails/{appId}", {"data": {
            "type": "betaAppReviewDetails", "id": "{appId}",
            "attributes": {"contactFirstName": "<jméno>", "contactLastName": "<příjmení>",
                           "contactPhone": "<telefon>", "contactEmail": CONTACT_EMAIL,
                           "demoAccountRequired": True, "demoAccountName": "<demo účet>",
                           "demoAccountPassword": "<heslo>", "notes": "<jak se přihlásit>"}}},
            note="⚠ názvy atributů ověř proti aktuální dokumentaci ASC API"),
        Req("asc", "POST", "/v1/betaAppLocalizations", {"data": {
            "type": "betaAppLocalizations",
            "attributes": {"locale": "en-US", "feedbackEmail": CONTACT_EMAIL,
                           "privacyPolicyUrl": f"https://lioilsources.github.io/{repo}/privacy.html",
                           "description": "<popis pro testery>"},
            "relationships": {"app": {"data": {"type": "apps", "id": "{appId}"}}}}},
            note="existující lokalizace → PATCH"),
        Req("asc", "GET", "/v1/builds?filter[app]={appId}&sort=-uploadedDate&limit=1",
            save={"buildId": "data.0.id"}, note="poslední build; musí být VALID"),
        Req("asc", "POST", "/v1/betaBuildLocalizations", {"data": {
            "type": "betaBuildLocalizations",
            "attributes": {"locale": "en-US", "whatsNew": "<co testovat>"},
            "relationships": {"build": {"data": {"type": "builds", "id": "{buildId}"}}}}},
            note="existující lokalizace → PATCH"),
        Req("asc", "GET", "/v1/apps/{appId}/betaGroups?limit=200", note=f"najdi id skupiny '{name}' → groupId"),
        Req("asc", "POST", "/v1/betaGroups/{groupId}/relationships/builds",
            {"data": [{"type": "builds", "id": "{buildId}"}]}),
        Req("asc", "POST", "/v1/betaAppReviewSubmissions", {"data": {
            "type": "betaAppReviewSubmissions",
            "relationships": {"build": {"data": {"type": "builds", "id": "{buildId}"}}}}}),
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


def cmd_beta(args, core) -> int:
    app = core.find_app(core.load_registry(), args.slug)
    if not app.get("bundle_id"):
        raise core.Fail("v registru chybí bundle_id")
    if args.action == "group":
        if args.apply:
            return apply_group(app, args.name)
        common.print_plan(group_plan(app, args.name))
        return 0
    print(f"# Beta App Review: {app['name']} (externí skupina {args.name})")
    print("Co musí být hotové, než build půjde do review:")
    for line in REVIEW_NEEDS:
        print(f"  - {line}")
    print("\n## Přes API")
    for r in review_plan(app, args.name):
        print("  " + r.line())
    if args.apply:
        raise core.Fail("beta review --apply zatím není: demo účet a telefon zadává Olin; "
                        "odešli v App Store Connect → TestFlight → skupina → Builds → + podle plánu výše")
    print("jen plán; odeslání do review až s buildem a demo účtem")
    return 0


def register(sub, core) -> dict:
    p = sub.add_parser("beta", help="TestFlight externí skupina (pilot) a Beta App Review")
    p.add_argument("action", choices=["group", "review"])
    p.add_argument("slug")
    p.add_argument("--name", default=DEFAULT_GROUP, help="název externí skupiny (výchozí Pilot)")
    p.add_argument("--apply", action="store_true")
    return {"beta": lambda a: cmd_beta(a, core)}
