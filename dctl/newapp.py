"""distctl new <slug> --name N --repo lioilsources/X --path <checkout> [--profile game] [--stack flutter]

Copies templates/app into the app checkout (never overwrites), fills in the placeholders
(__APP_DIR__, __APP_NAME__, __BUNDLE_ID__, __REPO__) and adds the registry entry.
"""
from __future__ import annotations

import json
import re
import shutil

TEMPLATE_DIRNAME = "templates/app"


def copy_template(src, dst, values: dict | None = None, dry: bool = False) -> list[str]:
    """Copy missing files; text files get the placeholders replaced. dry: only list them."""
    written = []
    for f in sorted(src.rglob("*")):
        if not f.is_file():
            continue
        rel = f.relative_to(src)
        target = dst / rel
        if target.exists():
            continue
        if dry:
            written.append(str(rel))
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(f, target)
        if values and f.suffix in (".yml", ".json", ".html", ".md"):
            text = target.read_text(encoding="utf-8")
            for k, v in values.items():
                text = text.replace(k, v)
            target.write_text(text, encoding="utf-8")
        written.append(str(rel))
    return written


def entry(args, core) -> dict:
    e = {k: None for k in core.FIELDS}
    bundle = args.bundle_id or "com.ol1n." + re.sub(r"[^a-z0-9]", "", args.slug)
    repo = args.repo if "/" in args.repo else f"lioilsources/{args.repo}"
    e.update(slug=args.slug, name=args.name, folder=args.name.replace(" ", ""), repo=repo,
             dir=args.dir, stack=args.stack, bundle_id=bundle, play_package=bundle,
             firebase_project="p2", profile=args.profile, iap=bool(args.iap),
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
    values = {"__APP_DIR__": args.dir or ".", "__APP_NAME__": e["folder"],
              "__BUNDLE_ID__": e["bundle_id"], "__REPO__": e["repo"].split("/")[-1]}
    if getattr(args, "backend", None):
        e["dart_defines"] = args.backend
    written = copy_template(core.DIST_ROOT / TEMPLATE_DIRNAME, dst, values, dry=getattr(args, "dry_run", False))
    for rel in written:
        print(f"  šablona: {rel}")
    if getattr(args, "dry_run", False):
        print(f"  registr: {args.slug} ({e['bundle_id']}) — nanečisto, nic nezapsáno")
        return 0
    if "store/forms.json" in written:
        f = dst / "store/forms.json"
        forms = json.loads(f.read_text(encoding="utf-8"))
        forms.update(profile=e["profile"], iap=e["iap"], telemetry=bool(e["telemetry"]))
        f.write_text(json.dumps(forms, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    apps.append(e)
    apps.sort(key=lambda a: a["slug"])
    reg_path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"  registr: {args.slug} ({e['bundle_id']}, firebase p2, profil {args.profile})")
    print("doplň: store/forms.json data_collected, docs/privacy.html, store/listing/*.json"
          + (", store/products.json" if e["iap"] else ""))
    print(f"dál: distctl doctor {args.slug} --path {dst}; distctl provision {args.slug}; "
          f"distctl checklist {args.slug}")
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
    p.add_argument("--iap", action="store_true", help="appka prodává balíčky (store/products.json)")
    p.add_argument("--backend", nargs="+", metavar="KEY",
                   help="klíče, které build potřebuje v repo variable DART_DEFINES (např. AVATAR_API_URL)")
    p.add_argument("--dry-run", action="store_true", help="jen vypíše, co by zapsal")
    return {"new": lambda a: cmd_new(a, core)}
