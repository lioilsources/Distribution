"""distctl new <slug> --name N --repo lioilsources/X --path <checkout> [--profile game] [--stack flutter]

Copies templates/app into the app checkout (never overwrites) and adds the registry entry.
"""
from __future__ import annotations

import json
import re
import shutil

TEMPLATE_DIRNAME = "templates/app"


def copy_template(src, dst) -> list[str]:
    written = []
    for f in sorted(src.rglob("*")):
        if not f.is_file():
            continue
        rel = f.relative_to(src)
        target = dst / rel
        if target.exists():
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(f, target)
        written.append(str(rel))
    return written


def entry(args, core) -> dict:
    e = {k: None for k in core.FIELDS}
    bundle = args.bundle_id or "com.ol1n." + re.sub(r"[^a-z0-9]", "", args.slug)
    e.update(slug=args.slug, name=args.name, folder=args.name.replace(" ", ""), repo=args.repo,
             dir=args.dir, stack=args.stack, bundle_id=bundle, play_package=bundle,
             firebase_project="p2", profile=args.profile, iap=False,
             telemetry=False if args.profile == "kids" else None, langs=["en", "cs"])
    return e


def cmd_new(args, core) -> int:
    from pathlib import Path
    reg_path = core.REGISTRY
    data = json.loads(reg_path.read_text(encoding="utf-8"))
    apps = data["apps"]
    if any(a["slug"] == args.slug for a in apps):
        raise core.Fail(f"{args.slug} už v registru je")
    e = entry(args, core)
    errs = core.check_registry(apps + [e])
    if errs:
        raise core.Fail("; ".join(errs))
    dst = Path(args.path)
    if not dst.is_dir():
        raise core.Fail(f"{dst} neexistuje")
    for rel in copy_template(core.DIST_ROOT / TEMPLATE_DIRNAME, dst):
        print(f"  šablona: {rel}")
    apps.append(e)
    apps.sort(key=lambda a: a["slug"])
    reg_path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"  registr: {args.slug} ({e['bundle_id']}, firebase p2, profil {args.profile})")
    print(f"dál: distctl provision {args.slug}; distctl checklist {args.slug}")
    return 0


def register(sub, core) -> dict:
    p = sub.add_parser("new", help="šablona do repa appky + záznam v registru")
    p.add_argument("slug")
    p.add_argument("--name", required=True)
    p.add_argument("--repo", required=True)
    p.add_argument("--path", required=True, help="checkout repa appky")
    p.add_argument("--dir", default=None, help="podsložka Flutter projektu, je-li")
    p.add_argument("--profile", choices=["kids", "game", "app"], default="app")
    p.add_argument("--stack", default="flutter")
    p.add_argument("--bundle-id")
    return {"new": lambda a: cmd_new(a, core)}
