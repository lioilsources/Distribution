"""distctl release <slug> [--tag vX.Y.Z[-alpha.N]] [--store] [--apply]

Preflight, then tag + push + watch. Tester builds (-alpha.N, -beta.N) are the session's call
(R7). A plain vX.Y.Z or --store needs the owner's literal words in DISTCTL_OWNER_SAID.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import time

from . import common

TAG_RE = re.compile(r"^v(\d+\.\d+\.\d+)(?:-(alpha|beta)\.\d+)?$")
VERSION_RE = re.compile(r"^version:\s*(\d+\.\d+\.\d+)(?:\+\d+)?\s*$", re.M)


def preflight(app: dict, tag: str, store: bool, core) -> list[tuple[str, str]]:
    """Return (level, message); any 'error' stops the release."""
    out: list[tuple[str, str]] = []
    m = TAG_RE.match(tag)
    if not m:
        return [("error", f"tag {tag}: čekám vX.Y.Z nebo vX.Y.Z-alpha.N / -beta.N")]
    tester = m.group(2) is not None
    if (store or not tester) and os.environ.get("DISTCTL_OWNER_SAID") != common.OWNER_WORDS:
        out.append(("error", "vydání do obchodu (čistý vX.Y.Z nebo --store) chce Olinovo "
                             f"„{common.OWNER_WORDS}“ v chatu; pak DISTCTL_OWNER_SAID="
                             f"\"{common.OWNER_WORDS}\". Viz shared/stores.md v DevConventions."))
    for lvl, check, detail in core.doctor_checks(app):
        if lvl == "error":
            out.append(("error", f"doctor {check}: {detail}"))
    root = core.app_checkout(app)
    if root is None:
        return out
    appdir = root / (app.get("dir") or ".")
    pub = core._read(appdir / "pubspec.yaml")
    if pub:
        v = VERSION_RE.search(pub)
        if not v:
            out.append(("error", "pubspec.yaml: version nenalezena"))
        elif v.group(1) != m.group(1):
            out.append(("error", f"pubspec.yaml má {v.group(1)}, tag {tag}"))
    elif (app.get("stack") or "flutter") == "flutter":
        out.append(("warn", "pubspec.yaml nenalezen"))
    if store:
        listing = sorted((root / "store" / "listing").glob("*.json"))
        if not listing:
            out.append(("error", "--store: chybí store/listing/*.json"))
        for f in listing:
            try:
                data = json.loads(core._read(f))
            except json.JSONDecodeError:
                out.append(("error", f"{f.name}: neplatný JSON"))
                continue
            if not str(data.get("whats_new", "")).strip():
                out.append(("error", f"{f.name}: chybí whats_new"))
    if os.environ.get("DISTCTL_ALLOW_SECRET_LIST") == "1" and app.get("repo"):
        lvl, _, detail = core.secret_names_check(app["repo"])
        if lvl == "error":
            out.append(("error", f"secrets: {detail}"))
    return out


def commands(app: dict, tag: str, core) -> list[list[str]]:
    root = core.app_checkout(app)
    r = str(root) if root else "<repo>"
    return [["git", "-C", r, "tag", tag], ["git", "-C", r, "push", "origin", tag]]


def cmd_release(args, core) -> int:
    app = core.find_app(core.load_registry(), args.slug)
    if not args.tag:
        raise core.Fail("chybí --tag vX.Y.Z[-alpha.N]")
    problems = preflight(app, args.tag, args.store, core)
    for lvl, msg in problems:
        print(f"  {lvl:<5} {msg}")
    if any(lvl == "error" for lvl, _ in problems):
        print("release zastaven: oprav chyby výše")
        return 1
    cmds = commands(app, args.tag, core)
    for c in cmds:
        print("  $ " + " ".join(c))
    print(f"  $ gh run watch --repo {app.get('repo')} <run> --exit-status   # release-ios, release-android")
    if args.store:
        print(f"  pak: distctl store push {app['slug']} --apply; distctl submit (App Review, Play produkce)")
    if not args.apply:
        print("dry run; naostro --apply")
        return 0
    return apply(app, args.tag, cmds, core)


def apply(app: dict, tag: str, cmds: list[list[str]], core) -> int:  # pragma: no cover - pushes
    root = core.app_checkout(app)
    if subprocess.run(["git", "-C", str(root), "status", "--porcelain", "--untracked-files=no"],
                      capture_output=True, text=True).stdout.strip():
        raise core.Fail("repo má necommitnuté změny")
    head = subprocess.run(["git", "-C", str(root), "rev-parse", "HEAD"], capture_output=True, text=True).stdout
    up = subprocess.run(["git", "-C", str(root), "rev-parse", "@{u}"], capture_output=True, text=True).stdout
    if head != up:
        raise core.Fail("HEAD není pushnutý; tag jen na pushnutý commit")
    for c in cmds:
        subprocess.run(c, check=True)
    time.sleep(15)
    runs = json.loads(subprocess.run(
        ["gh", "run", "list", "--repo", app["repo"], "--branch", tag, "--json", "databaseId,name",
         "--limit", "10"], capture_output=True, text=True, check=True).stdout or "[]")
    worst = 0
    for run in runs:
        rc = subprocess.run(["gh", "run", "watch", str(run["databaseId"]), "--repo", app["repo"],
                             "--exit-status"]).returncode
        print(f"{run['name']}: {'ok' if rc == 0 else 'FAIL'}")
        worst = worst or rc
    return worst


def register(sub, core) -> dict:
    p = sub.add_parser("release", help="kontrola předem, tag, sledování CI")
    p.add_argument("slug")
    p.add_argument("--tag")
    p.add_argument("--store", action="store_true", help="i odeslání do obchodů (chce Olinovo slovo)")
    p.add_argument("--apply", action="store_true")
    return {"release": lambda a: cmd_release(a, core)}
