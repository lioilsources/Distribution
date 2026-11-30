#!/usr/bin/env python3
"""asc-provision.py — App ID + App Store provisioning profile via the ASC API.

Bez závislostí (python3 + openssl). Tajné hodnoty nevypisuje.

  asc-provision.py --key-id XXX --issuer <uuid> Alchymio=com.ol1n.chemomat MegaJob=com.ol1n.megajob

Pro každý pár <složka>=<bundle id>:
  1. najde App ID (bundleIds), chybí-li, založí ho (platforma IOS),
  2. najde aktivní profil "<složka> AppStore" (IOS_APP_STORE), chybí-li, založí ho
     se všemi platnými distribučními certifikáty účtu,
  3. uloží ho do Apple/<složka>/<složka>_AppStore.mobileprovision.

Pak setup-gh-secrets.sh --repo lioilsources/<repo> --app <složka> profil najde sám.
Záznam appky v App Store Connect (My Apps → New App) API založit neumí; ověří ho asc-check.py.

Klíč: --key, jinak Apple/_Keys/AuthKey_<key-id>.p8 vedle tohoto skriptu.
"""
import argparse, base64, json, pathlib, subprocess, sys, time, urllib.error, urllib.parse, urllib.request

API = "https://api.appstoreconnect.apple.com/v1"
ROOT = pathlib.Path(__file__).resolve().parent.parent


def b64(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def der_to_raw(der: bytes) -> bytes:
    """ECDSA signature from openssl is DER SEQUENCE{r, s}; JWT ES256 wants r||s, 32 B each."""
    i = 2 if der[1] < 0x80 else 3
    out = b""
    for _ in range(2):
        n = der[i + 1]
        out += der[i + 2:i + 2 + n].lstrip(b"\0").rjust(32, b"\0")
        i += 2 + n
    return out


def token(key: str, key_id: str, issuer: str) -> str:
    head = b64(json.dumps({"alg": "ES256", "kid": key_id, "typ": "JWT"}).encode())
    now = int(time.time())
    body = b64(json.dumps({"iss": issuer, "iat": now, "exp": now + 1200, "aud": "appstoreconnect-v1"}).encode())
    msg = f"{head}.{body}".encode()
    der = subprocess.run(["openssl", "dgst", "-sha256", "-sign", key], input=msg,
                         capture_output=True, check=True).stdout
    return f"{head}.{body}.{b64(der_to_raw(der))}"


class ASC:
    def __init__(self, jwt: str):
        self.h = {"Authorization": "Bearer " + jwt, "Content-Type": "application/json"}

    def call(self, method: str, path: str, query: dict | None = None, body: dict | None = None) -> dict:
        url = f"{API}/{path}" + (f"?{urllib.parse.urlencode(query)}" if query else "")
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(url, data=data, method=method, headers=self.h)
        try:
            return json.load(urllib.request.urlopen(req, timeout=60))
        except urllib.error.HTTPError as e:
            detail = ""
            try:
                errs = json.load(e).get("errors", [])
                detail = "; ".join(x.get("detail") or x.get("title", "") for x in errs)
            except Exception:
                pass
            raise SystemExit(f"❌  ASC API {method} {path}: HTTP {e.code} {detail}".rstrip())


def bundle_id(asc: ASC, ident: str, name: str) -> str:
    found = [x for x in asc.call("GET", "bundleIds", {"filter[identifier]": ident, "limit": 200})["data"]
             if x["attributes"]["identifier"] == ident]
    if found:
        return found[0]["id"]
    created = asc.call("POST", "bundleIds", body={"data": {"type": "bundleIds", "attributes": {
        "identifier": ident, "name": name, "platform": "IOS"}}})
    print(f"   App ID {ident} založeno")
    return created["data"]["id"]


def distribution_certs(asc: ASC) -> list[str]:
    now = time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime())
    certs = asc.call("GET", "certificates", {"filter[certificateType]": "DISTRIBUTION,IOS_DISTRIBUTION",
                                             "limit": 200})["data"]
    valid = [c["id"] for c in certs if c["attributes"].get("expirationDate", "") > now]
    if not valid:
        raise SystemExit("❌  Účet nemá platný distribuční certifikát (Apple Distribution).")
    return valid


def profile(asc: ASC, name: str, bid: str, certs: list[str]) -> bytes:
    for p in asc.call("GET", "profiles", {"filter[name]": name, "limit": 200})["data"]:
        a = p["attributes"]
        if a["name"] == name and a["profileState"] == "ACTIVE" and a["profileType"] == "IOS_APP_STORE":
            print(f"   profil '{name}' už existuje, stahuju")
            return base64.b64decode(a["profileContent"])
    created = asc.call("POST", "profiles", body={"data": {
        "type": "profiles",
        "attributes": {"name": name, "profileType": "IOS_APP_STORE"},
        "relationships": {
            "bundleId": {"data": {"type": "bundleIds", "id": bid}},
            "certificates": {"data": [{"type": "certificates", "id": c} for c in certs]},
        }}})
    print(f"   profil '{name}' založen")
    return base64.b64decode(created["data"]["attributes"]["profileContent"])


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--key-id", required=True)
    ap.add_argument("--issuer", required=True)
    ap.add_argument("--key", help="AuthKey_*.p8 (default Apple/_Keys/AuthKey_<key-id>.p8)")
    ap.add_argument("apps", nargs="+", metavar="Složka=bundle.id")
    a = ap.parse_args()

    key = a.key or str(ROOT / "Apple" / "_Keys" / f"AuthKey_{a.key_id}.p8")
    if not pathlib.Path(key).is_file():
        print(f"❌  Klíč {key} neexistuje.", file=sys.stderr)
        return 2
    pairs = []
    for item in a.apps:
        folder, sep, ident = item.partition("=")
        if not sep or not folder or not ident:
            print(f"❌  '{item}': čekám Složka=bundle.id", file=sys.stderr)
            return 2
        pairs.append((folder, ident))

    asc = ASC(token(key, a.key_id, a.issuer))
    certs = distribution_certs(asc)
    failed = 0
    for folder, ident in pairs:
        print(f"▶  {folder} ({ident})")
        try:
            bid = bundle_id(asc, ident, folder)
            content = profile(asc, f"{folder} AppStore", bid, certs)
        except SystemExit as e:
            print(e, file=sys.stderr)
            failed += 1
            continue
        out = ROOT / "Apple" / folder / f"{folder}_AppStore.mobileprovision"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(content)
        print(f"✅  {out.relative_to(ROOT)}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
