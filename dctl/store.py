"""distctl store pull|push <slug>, distctl iap sync <slug>: request plans for ASC and Play.

Listing fields and limits: DevConventions shared/stores/vzhled.md. Sources in the app repo:
store/listing/<lang>.json and store/products.json. Prices only from tiers (core.iap_plan).
"""
from __future__ import annotations

import json
import os

from . import common
from .common import Req

# field: (App Store limit, Play limit); None = the store has no such field.
LIMITS = {
    "name": (30, 30), "subtitle": (30, None), "keywords": (100, None), "promo": (170, None),
    "short": (None, 80), "description": (4000, 4000), "whats_new": (4000, 500),
}
REQUIRED = ("name", "description")
ASC_LOCALE = {"en": "en-US", "cs": "cs", "sk": "sk", "de": "de-DE", "fr": "fr-FR", "es": "es-ES",
              "it": "it", "pt": "pt-BR", "ja": "ja", "ko": "ko", "pl": "pl"}
PLAY_LOCALE = {"en": "en-US", "cs": "cs-CZ", "sk": "sk", "de": "de-DE", "fr": "fr-FR", "es": "es-ES",
               "it": "it-IT", "pt": "pt-BR", "ja": "ja-JP", "ko": "ko-KR", "pl": "pl-PL"}


def load_listings(root, core) -> dict[str, dict]:
    d = root / "store" / "listing"
    files = sorted(d.glob("*.json")) if d.is_dir() else []
    if not files:
        raise core.Fail("chybí store/listing/<jazyk>.json (šablona: Distribution/templates/app)")
    return {f.stem: json.loads(core._read(f)) for f in files}


def validate(listings: dict[str, dict]) -> list[str]:
    errs = []
    for lang, data in listings.items():
        if lang not in ASC_LOCALE:
            errs.append(f"{lang}: neznámý jazyk (doplň mapu jazyků)")
        for k in REQUIRED:
            if not str(data.get(k, "")).strip():
                errs.append(f"{lang}: chybí {k}")
        for k, v in data.items():
            if k not in LIMITS:
                errs.append(f"{lang}: neznámé pole {k}")
                continue
            for store, lim in zip(("App Store", "Play"), LIMITS[k]):
                if lim is not None and len(str(v)) > lim:
                    errs.append(f"{lang}.{k}: {len(str(v))} znaků, {store} dovolí {lim}")
        kw = str(data.get("keywords", ""))
        if ", " in kw:
            errs.append(f"{lang}.keywords: čárky bez mezer")
    return errs


def push_plan(app: dict, listings: dict[str, dict]) -> list[Req]:
    bid = app["bundle_id"]
    pkg = app.get("play_package") or bid
    reqs = [
        Req("asc", "GET", f"/v1/apps?filter[bundleId]={bid}", save={"appId": "data.0.id"}),
        Req("asc", "GET", "/v1/apps/{appId}/appInfos", save={"appInfoId": "data.0.id"},
            note="⚠ první appInfo; při dvou (živá + rozpracovaná) vyber tu v PREPARE_FOR_SUBMISSION"),
        Req("asc", "GET", "/v1/apps/{appId}/appStoreVersions?filter[appStoreState]=PREPARE_FOR_SUBMISSION",
            save={"versionId": "data.0.id"}),
    ]
    for lang, d in listings.items():
        loc = ASC_LOCALE[lang]
        info = {k2: d[k] for k, k2 in (("name", "name"), ("subtitle", "subtitle")) if k in d}
        reqs.append(Req("asc", "POST", "/v1/appInfoLocalizations", {"data": {
            "type": "appInfoLocalizations", "attributes": {"locale": loc, **info},
            "relationships": {"appInfo": {"data": {"type": "appInfos", "id": "{appInfoId}"}}}}},
            note="existující lokalizace → PATCH /v1/appInfoLocalizations/{id}"))
        ver = {k2: d[k] for k, k2 in (("description", "description"), ("keywords", "keywords"),
                                      ("promo", "promotionalText"), ("whats_new", "whatsNew")) if k in d}
        reqs.append(Req("asc", "POST", "/v1/appStoreVersionLocalizations", {"data": {
            "type": "appStoreVersionLocalizations", "attributes": {"locale": loc, **ver},
            "relationships": {"appStoreVersion": {"data": {"type": "appStoreVersions", "id": "{versionId}"}}}}},
            note="existující lokalizace → PATCH"))
    reqs.append(Req("play", "POST", f"/applications/{pkg}/edits", {}, save={"editId": "id"}))
    for lang, d in listings.items():
        body = {"language": PLAY_LOCALE[lang], "title": d["name"],
                "shortDescription": d.get("short", ""), "fullDescription": d["description"]}
        reqs.append(Req("play", "PUT", f"/applications/{pkg}/edits/{{editId}}/listings/{PLAY_LOCALE[lang]}", body))
    reqs.append(Req("play", "POST", f"/applications/{pkg}/edits/{{editId}}:commit"))
    return reqs


def pull_plan(app: dict) -> list[Req]:
    bid = app["bundle_id"]
    pkg = app.get("play_package") or bid
    return [
        Req("asc", "GET", f"/v1/apps?filter[bundleId]={bid}", save={"appId": "data.0.id"}),
        Req("asc", "GET", "/v1/apps/{appId}/appInfos?include=appInfoLocalizations"),
        Req("asc", "GET", "/v1/apps/{appId}/appStoreVersions?include=appStoreVersionLocalizations&limit=1"),
        Req("play", "POST", f"/applications/{pkg}/edits", {}, save={"editId": "id"}),
        Req("play", "GET", f"/applications/{pkg}/edits/{{editId}}/listings"),
        Req("play", "DELETE", f"/applications/{pkg}/edits/{{editId}}", note="jen čtení, edit se zahodí"),
    ]


def iap_sync_plan(app: dict, plan: list[dict], titles: dict) -> list[Req]:
    bid = app["bundle_id"]
    pkg = app.get("play_package") or bid
    reqs = [Req("asc", "GET", f"/v1/apps?filter[bundleId]={bid}", save={"appId": "data.0.id"})]
    for i, p in enumerate(plan):
        pid, price = p["product_id"], p["price_usd"]
        name = titles.get(p["product_id"], pid.rsplit(".", 1)[-1])
        reqs += [
            Req("asc", "POST", "/v2/inAppPurchases", {"data": {
                "type": "inAppPurchases",
                "attributes": {"name": name[:30], "productId": pid, "inAppPurchaseType": "NON_CONSUMABLE"},
                "relationships": {"app": {"data": {"type": "apps", "id": "{appId}"}}}}},
                save={f"iap{i}": "data.id"}, note="existuje-li, přeskočit"),
            Req("asc", "GET", f"/v2/inAppPurchases/{{iap{i}}}/pricePoints?filter[territory]=USA&limit=200",
                note=f"vyber bod s customerPrice == {price}"),
            Req("asc", "POST", "/v1/inAppPurchasePriceSchedules", {"data": {
                "type": "inAppPurchasePriceSchedules",
                "relationships": {"inAppPurchase": {"data": {"type": "inAppPurchases", "id": f"{{iap{i}}}"}},
                                  "baseTerritory": {"data": {"type": "territories", "id": "USA"}}}}},
                note=f"+ manualPrices = bod ${price}; ostatní měny přepočte Apple"),
            Req("play", "PUT", f"/applications/{pkg}/inappproducts/{pid}?autoConvertMissingPrices=true", {
                "packageName": pkg, "sku": pid, "status": "active", "purchaseType": "managedUser",
                "defaultPrice": {"priceMicros": str(int(round(float(price) * 1_000_000))), "currency": "USD"},
                "listings": {"en-US": {"title": name[:55], "description": name[:80]}}},
                note="⚠ Play přechází na monetization.onetimeproducts; ověř, že inappproducts ještě přijímá zápis"),
        ]
    return reqs


def _root(app, core):
    root = core.app_checkout(app)
    if root is None:
        raise core.Fail("repo appky nenalezeno pod DEV_ROOT")
    return root


def _apply(reqs: list[Req], app: dict, core) -> int:  # pragma: no cover - real store APIs
    prov, asc = common.asc_client()
    sa = os.environ.get("DISTCTL_PLAY_SA") or str(core.DIST_ROOT / "Android" / "_GoogleConsole" / "GooglePlay" / "service-account.json")
    token = common.google_token(sa) if any(r.api == "play" for r in reqs) else None
    common.execute(reqs, asc.h, token)
    return 0


def cmd_store(args, core) -> int:
    app = core.find_app(core.load_registry(), args.slug)
    if not app.get("bundle_id"):
        raise core.Fail("v registru chybí bundle_id")
    if args.action == "pull":
        reqs = pull_plan(app)
    else:
        listings = load_listings(_root(app, core), core)
        errs = validate(listings)
        if errs:
            for e in errs:
                print(f"  error {e}")
            return 1
        reqs = push_plan(app, listings)
    if not args.apply:
        common.print_plan(reqs)
        return 0
    return _apply(reqs, app, core)


def cmd_iap_sync(args, core) -> int:
    app = core.find_app(core.load_registry(), args.slug)
    if not app.get("bundle_id"):
        raise core.Fail("v registru chybí bundle_id")
    root = _root(app, core)
    f = root / (app.get("dir") or ".") / "store" / "products.json"
    if not f.is_file():
        f = root / "store" / "products.json"
    if not f.is_file():
        raise core.Fail("chybí store/products.json")
    products = json.loads(core._read(f))
    plan = core.iap_plan(app, products)
    titles = {}
    base = f"com.ol1n.{app['slug']}"
    for p in products.get("products", []):
        if isinstance(p, dict) and p.get("title"):
            pid = p.get("product_id") or (f"{base}.pack.{p['id']}" if p.get("tier") == "pack" else f"{base}.{p['id']}")
            titles[pid] = p["title"]
    reqs = iap_sync_plan(app, plan, titles)
    if not args.apply:
        common.print_plan(reqs)
        return 0
    return _apply(reqs, app, core)


def register(sub, core) -> dict:
    p = sub.add_parser("store", help="texty v obchodech ze store/listing")
    p.add_argument("action", choices=["pull", "push"])
    p.add_argument("slug")
    p.add_argument("--apply", action="store_true")
    return {"store": lambda a: cmd_store(a, core)}
