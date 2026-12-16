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


def preflight(app: dict, tag: str, store: bool, core, path=None) -> list[tuple[str, str]]:
    """Return (level, message); any 'error' stops the release. Dry run and --apply run the
    same checks, so a dry run that passes is what --apply will do."""
    out: list[tuple[str, str]] = []
    m = TAG_RE.match(tag)
    if not m:
        return [("error", f"tag {tag}: čekám vX.Y.Z nebo vX.Y.Z-alpha.N / -beta.N")]
    tester = m.group(2) is not None
    if (store or not tester) and os.environ.get("DISTCTL_OWNER_SAID") != common.OWNER_WORDS:
        out.append(("error", "vydání do obchodu (čistý vX.Y.Z nebo --store) chce Olinovo "
                             f"„{common.OWNER_WORDS}“ v chatu; pak DISTCTL_OWNER_SAID="
                             f"\"{common.OWNER_WORDS}\". Viz shared/stores.md v DevConventions."))
    secrets_checked = False
    for lvl, check, detail in core.doctor_checks(app, path):
        if lvl == "error":
            out.append(("error", f"doctor {check}: {detail}"))
        if check == "secrets" and lvl in ("ok", "error"):
            secrets_checked = True
    if not secrets_checked:
        # No view of the repo's GitHub secrets: the local sources must at least exist,
        # otherwise the tag goes out and CI fails on signing.
        rows = core.secrets_plan(app)
        missing = [n for n, _, ok in rows if ok is False]
        if missing:
            out.append(("error", "secrets v GitHubu neověřené a lokálně chybí: " + ", ".join(missing)
                        + " (" + "; ".join(core.missing_hints(rows)) + ")"))
    out.append(("warn", "záznam appky v ASC a Firebase appka se neověřují (provision čte API jen s --apply)"))
    root = core.app_checkout(app, path)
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
    return out


def commands(app: dict, tag: str, core, path=None) -> list[list[str]]:
    root = core.app_checkout(app, path)
    r = str(root) if root else "<repo>"
    return [["git", "-C", r, "tag", tag], ["git", "-C", r, "push", "origin", tag]]


def cmd_release(args, core) -> int:
    app = core.find_app(core.load_registry(), args.slug)
    if not args.tag:
        raise core.Fail("chybí --tag vX.Y.Z[-alpha.N]")
    path = getattr(args, "path", None)
    problems = preflight(app, args.tag, args.store, core, path)
    for lvl, msg in problems:
        print(f"  {lvl:<5} {msg}")
    if any(lvl == "error" for lvl, _ in problems):
        print("release zastaven: oprav chyby výše" + ("; --apply odmítnuto" if args.apply else ""))
        return 1
    cmds = commands(app, args.tag, core, path)
    for c in cmds:
        print("  $ " + " ".join(c))
    print(f"  $ gh run watch --repo {core.repo_full(app)} <run> --exit-status   # Release (ios, android)")
    if args.store:
        print(f"  pak: distctl store push {app['slug']} --apply; distctl submit (App Review, Play produkce)")
    if not args.apply:
        print("dry run; naostro --apply")
        return 0
    return apply(app, args.tag, cmds, core, path)


def apply(app: dict, tag: str, cmds: list[list[str]], core, path=None) -> int:  # pragma: no cover - pushes
    root = core.app_checkout(app, path)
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
        ["gh", "run", "list", "--repo", core.repo_full(app), "--branch", tag, "--json", "databaseId,name",
         "--limit", "10"], capture_output=True, text=True, check=True).stdout or "[]")
    worst = 0
    for run in runs:
        rc = subprocess.run(["gh", "run", "watch", str(run["databaseId"]), "--repo", core.repo_full(app),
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
    p.add_argument("--path", help="checkout repa appky (jinak DEV_ROOT/<repo>)")
    return {"release": lambda a: cmd_release(a, core)}
