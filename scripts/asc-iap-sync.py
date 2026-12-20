#!/usr/bin/env python3
"""asc-iap-sync.py — create missing non-consumable IAPs in App Store Connect from a spec.

For each product in the spec that the app does not have yet: create it, add localizations,
set the USD price (Apple converts other currencies) and make it available in all territories.
Existing products are never changed or deleted. Nothing is submitted for review.
At the end every product in the spec is read back: state and USD price from the API.

  asc-iap-sync.py --apple-id 6841283987 --spec spec.json            # plan only
  asc-iap-sync.py --apple-id 6841283987 --spec spec.json --apply

spec.json:
  {"products": [{"product_id": "com.ol1n.app.pack.x", "price_usd": "0.99",
                 "reference_name": "Pack X",
                 "localizations": {"en-US": {"name": "...", "description": "..."},
                                   "cs": {"name": "...", "description": "..."}}}]}

Limits checked before any write: name <= 30, description <= 45, reference name <= 64.
The key comes from distctl (Distribution/Apple/_Keys, id in the machine env); openssl reads
the .p8, this process never does. Secret values are never printed.
"""
import argparse
import json
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from dctl import common  # noqa: E402

BASE = "https://api.appstoreconnect.apple.com"
LIMITS = {"name": 30, "description": 45}


class Api:
    def __init__(self, headers: dict):
        self.h = headers

    def call(self, method: str, path: str, query: dict | None = None, body: dict | None = None) -> dict:
        url = f"{BASE}/{path}" + (f"?{urllib.parse.urlencode(query)}" if query else "")
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(url, data=data, method=method, headers=self.h)
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                raw = r.read()
                return json.loads(raw) if raw else {}
        except urllib.error.HTTPError as e:
            try:
                errs = json.load(e).get("errors", [])
                detail = "; ".join(x.get("detail") or x.get("title", "") for x in errs)
            except Exception:
                detail = ""
            raise RuntimeError(f"{method} {path}: HTTP {e.code} {detail}".rstrip()) from None

    def all(self, path: str, query: dict) -> list:
        out, q = [], dict(query)
        while True:
            r = self.call("GET", path, q)
            out += r.get("data", [])
            nxt = r.get("links", {}).get("next")
            if not nxt:
                return out
            path = nxt.split(BASE + "/", 1)[1].split("?", 1)[0]
            q = dict(urllib.parse.parse_qsl(urllib.parse.urlparse(nxt).query))


def validate(spec: dict) -> list[str]:
    errs = []
    for p in spec.get("products", []):
        pid = p.get("product_id", "?")
        if len(p.get("reference_name", "")) > 64:
            errs.append(f"{pid}: reference_name > 64")
        if not p.get("price_usd"):
            errs.append(f"{pid}: missing price_usd")
        for loc, d in p.get("localizations", {}).items():
            for k, lim in LIMITS.items():
                if len(d.get(k, "")) > lim:
                    errs.append(f"{pid} {loc}.{k}: {len(d[k])} chars, Apple allows {lim}")
    return errs


def existing(api: Api, apple_id: str) -> dict:
    rows = api.all(f"v1/apps/{apple_id}/inAppPurchasesV2",
                   {"limit": "200", "fields[inAppPurchases]": "productId,state,name"})
    return {x["attributes"]["productId"]: x for x in rows}


def price_point(api: Api, iap_id: str, price: str) -> str:
    pts = api.all(f"v2/inAppPurchases/{iap_id}/pricePoints",
                  {"filter[territory]": "USA", "limit": "200"})
    for pt in pts:
        if pt["attributes"]["customerPrice"] == price:
            return pt["id"]
    raise RuntimeError(f"no USA price point {price}")


def usd_price(api: Api, iap_id: str) -> str:
    try:
        r = api.call("GET", f"v2/inAppPurchases/{iap_id}/iapPriceSchedule")
        sid = r["data"]["id"]
        m = api.call("GET", f"v1/inAppPurchasePriceSchedules/{sid}/manualPrices",
                     {"include": "inAppPurchasePricePoint,territory", "filter[territory]": "USA"})
        for inc in m.get("included", []):
            if inc["type"] == "inAppPurchasePricePoints":
                return inc["attributes"]["customerPrice"]
    except RuntimeError:
        pass
    return "-"


def create(api: Api, apple_id: str, p: dict, territories: list[str]) -> str:
    r = api.call("POST", "v2/inAppPurchases", body={"data": {
        "type": "inAppPurchases",
        "attributes": {"name": p["reference_name"], "productId": p["product_id"],
                       "inAppPurchaseType": "NON_CONSUMABLE"},
        "relationships": {"app": {"data": {"type": "apps", "id": apple_id}}}}})
    iap = r["data"]["id"]
    for loc, d in p.get("localizations", {}).items():
        api.call("POST", "v1/inAppPurchaseLocalizations", body={"data": {
            "type": "inAppPurchaseLocalizations",
            "attributes": {"locale": loc, "name": d["name"], "description": d["description"]},
            "relationships": {"inAppPurchaseV2": {"data": {"type": "inAppPurchases", "id": iap}}}}})
    pp = price_point(api, iap, p["price_usd"])
    api.call("POST", "v1/inAppPurchasePriceSchedules", body={
        "data": {"type": "inAppPurchasePriceSchedules",
                 "relationships": {
                     "inAppPurchase": {"data": {"type": "inAppPurchases", "id": iap}},
                     "baseTerritory": {"data": {"type": "territories", "id": "USA"}},
                     "manualPrices": {"data": [{"type": "inAppPurchasePrices", "id": "${p0}"}]}}},
        "included": [{"type": "inAppPurchasePrices", "id": "${p0}",
                      "attributes": {"startDate": None},
                      "relationships": {"inAppPurchasePricePoint": {
                          "data": {"type": "inAppPurchasePricePoints", "id": pp}}}}]})
    api.call("POST", "v1/inAppPurchaseAvailabilities", body={"data": {
        "type": "inAppPurchaseAvailabilities",
        "attributes": {"availableInNewTerritories": True},
        "relationships": {
            "inAppPurchase": {"data": {"type": "inAppPurchases", "id": iap}},
            "availableTerritories": {"data": [{"type": "territories", "id": t} for t in territories]}}}})
    return iap


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--apple-id", required=True)
    ap.add_argument("--spec", required=True)
    ap.add_argument("--apply", action="store_true")
    a = ap.parse_args()
    spec = json.loads(Path(a.spec).read_text())
    errs = validate(spec)
    if errs:
        for e in errs:
            print(f"error {e}")
        return 1
    _, asc = common.asc_client()
    api = Api(asc.h)
    have = existing(api, a.apple_id)
    todo = [p for p in spec["products"] if p["product_id"] not in have]
    for p in spec["products"]:
        print(f"{'create' if p in todo else 'exists'}  {p['product_id']}  ${p['price_usd']}")
    if not a.apply:
        print("plan only; --apply to create")
        return 0
    territories = [t["id"] for t in api.all("v1/territories", {"limit": "200"})]
    failed = 0
    for p in todo:
        try:
            create(api, a.apple_id, p, territories)
        except RuntimeError as e:
            failed += 1
            print(f"FAILED {p['product_id']}: {e}")
    have = existing(api, a.apple_id)
    print("\nread back:")
    for p in spec["products"]:
        x = have.get(p["product_id"])
        if not x:
            print(f"  missing  {p['product_id']}")
            continue
        print(f"  {x['attributes']['state']:<20} ${usd_price(api, x['id']):<6} {p['product_id']}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
