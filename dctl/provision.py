"""distctl provision <slug> [--apply]: App ID, profile, TestFlight group Alfa, Firebase app, keystore.

Order per Distribution#7: App ID → profile → app record (owner) → Alfa → Firebase → keystore.
Firebase project IDs live in the private config (DevConventions shared/stores/ucty.md);
here they arrive by alias through env DISTCTL_FIREBASE_<ALIAS>, e.g. DISTCTL_FIREBASE_P2.
"""
from __future__ import annotations

import os
import subprocess

from . import common

# R5: new Android apps share one upload keystore.
SHARED_KEYSTORE = "Android/_shared/upload-keystore.jks"


def steps(app: dict, core) -> list[dict]:
    bid = app.get("bundle_id")
    if not bid:
        raise core.Fail("v registru chybí bundle_id")
    folder = app.get("folder") or app["name"]
    pkg = app.get("play_package") or bid
    alias = app.get("firebase_project") or "p2"
    per_app_ks = core.DIST_ROOT / "Android" / folder / "upload-keystore.jks"
    shared_ks = core.DIST_ROOT / SHARED_KEYSTORE
    profiles = list((core.DIST_ROOT / "Apple" / folder).glob("*.mobileprovision"))
    return [
        {"id": "app-id", "who": "distctl", "what": f"App ID {bid} (bundleIds, IOS)",
         "done": None},
        {"id": "profile", "who": "distctl", "what": f"profil '{folder} AppStore' → Apple/{folder}/",
         "done": bool(profiles)},
        {"id": "app-record", "who": "Olin",
         "what": "záznam appky v App Store Connect (API neumí), heslo a 2FA do terminálu:",
         "cmd": f'fastlane produce create --app_identifier {bid} --app_name "{app["name"]}" '
                f"--skip_devcenter --language en-US --sku {app['slug']}",
         "done": None},
        {"id": "alfa", "who": "distctl",
         "what": "TestFlight interní skupina Alfa s přístupem ke všem buildům "
                 "(POST /v1/betaGroups ⚠ ověř, že API dovolí isInternalGroup při založení)",
         "done": None},
        {"id": "firebase", "who": "distctl",
         "what": f"Firebase Android appka {pkg} v projektu {alias}, skupina alfa",
         "cmd": f"firebase apps:create ANDROID {app['name']} --package-name {pkg} --project <{alias}> && "
                f"firebase appdistribution:group:create alfa alfa --project <{alias}>",
         "done": None},
        {"id": "keystore", "who": "distctl",
         "what": f"upload keystore Android/{folder}/ (nová appka: vytvoří `distctl secrets sync "
                 f"{app['slug']} --new-keystore --apply` a uloží do Bitwardenu)",
         "done": shared_ks.exists() or per_app_ks.exists()},
    ]


def cmd_provision(args, core) -> int:
    app = core.find_app(core.load_registry(), args.slug)
    plan = steps(app, core)
    for s in plan:
        mark = {True: "hotovo", False: "chybí ", None: "ověří se"}[s["done"]]
        print(f"[{mark}] {s['who']:<7} {s['what']}")
        if s.get("cmd"):
            print(f"           {s['cmd']}")
    if not args.apply:
        print("dry run; naostro --apply (záznam appky v ASC zůstává na Olinovi)")
        return 0
    return apply(app, plan, core)


def apply(app: dict, plan: list[dict], core) -> int:  # pragma: no cover - needs real keys
    prov, asc = common.asc_client()
    folder = app.get("folder") or app["name"]
    bid = prov.bundle_id(asc, app["bundle_id"], folder)
    content = prov.profile(asc, f"{folder} AppStore", bid, prov.distribution_certs(asc))
    out = core.DIST_ROOT / "Apple" / folder / f"{folder}_AppStore.mobileprovision"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(content)
    apps = asc.call("GET", "apps", {"filter[bundleId]": app["bundle_id"]}).get("data", [])
    if not apps:
        print("záznam appky v ASC chybí; Olin spustí příkaz výše a pak znovu provision --apply")
        return 3
    app_id = apps[0]["id"]
    groups = asc.call("GET", f"apps/{app_id}/betaGroups").get("data", [])
    if not any(g["attributes"].get("isInternalGroup") and g["attributes"].get("hasAccessToAllBuilds")
               for g in groups):
        asc.call("POST", "betaGroups", body={"data": {
            "type": "betaGroups",
            "attributes": {"name": "Alfa", "isInternalGroup": True, "hasAccessToAllBuilds": True},
            "relationships": {"app": {"data": {"type": "apps", "id": app_id}}}}})
        print("Alfa založena")
    alias = (app.get("firebase_project") or "p2").upper()
    project = os.environ.get(f"DISTCTL_FIREBASE_{alias}")
    if not project:
        print(f"Firebase přeskočeno: chybí DISTCTL_FIREBASE_{alias}")
        return 1
    pkg = app.get("play_package") or app["bundle_id"]
    subprocess.run(["firebase", "apps:create", "ANDROID", app["name"], "--package-name", pkg,
                    "--project", project], check=False)
    subprocess.run(["firebase", "appdistribution:group:create", "alfa", "alfa", "--project", project],
                   check=False)
    return 0


def register(sub, core) -> dict:
    p = sub.add_parser("provision", help="App ID, profil, Alfa, Firebase, keystore")
    p.add_argument("slug")
    p.add_argument("--apply", action="store_true")
    return {"provision": lambda a: cmd_provision(a, core)}
