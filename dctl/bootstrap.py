"""distctl bootstrap-machine: put the signing keys from Bitwarden on this machine.

So far only the App Store Connect API keys: every vault attachment named
AuthKey_<KeyID>.p8 goes to Apple/_Keys/ with mode 600. The item is found by its attachment
names, so no vault item name lives in this public repo.

Olin runs it once per machine (it needs `export BW_SESSION=$(bw unlock --raw)`); sessions do not.
Key contents never pass through this process: `bw get attachment --output` writes the file.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
from pathlib import Path

from . import common

KEY_RE = re.compile(r"^AuthKey_[A-Za-z0-9]+(_[A-Za-z0-9-]+)?\.p8$")


def keys_dir() -> Path:
    return common.DIST_ROOT / "Apple" / "_Keys"


def _bw(args: list[str], run=subprocess.run) -> str:
    r = run(["bw", *args], capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(f"bw {args[0]} selhal: {(r.stderr or '').strip().splitlines()[-1:] or ['?']}")
    return r.stdout


def vault_keys(items: list[dict]) -> list[tuple[str, str, str]]:
    """(file name, item id, attachment id) for every .p8 key attachment; first one wins."""
    out, seen = [], set()
    for item in items:
        for att in item.get("attachments") or []:
            name = att.get("fileName") or ""
            if KEY_RE.match(name) and name not in seen:
                seen.add(name)
                out.append((name, item["id"], att["id"]))
    return sorted(out)


def plan(items: list[dict], dest: Path, force: bool = False) -> list[tuple[str, str, str, str]]:
    """(state, file name, item id, attachment id); state is 'new', 'replace' or 'ok'."""
    rows = []
    for name, item_id, att_id in vault_keys(items):
        exists = (dest / name).exists()
        state = "replace" if exists and force else "ok" if exists else "new"
        rows.append((state, name, item_id, att_id))
    return rows


def download(rows, dest: Path, run=subprocess.run) -> int:
    dest.mkdir(parents=True, exist_ok=True)
    done = 0
    for state, name, item_id, att_id in rows:
        if state == "ok":
            continue
        tmp = dest / f".{name}.part"
        old = os.umask(0o077)
        try:
            _bw(["get", "attachment", att_id, "--itemid", item_id, "--output", str(tmp)], run)
        finally:
            os.umask(old)
        if not tmp.is_file() or tmp.stat().st_size == 0:
            tmp.unlink(missing_ok=True)
            raise RuntimeError(f"{name}: bw nic nezapsal")
        os.chmod(tmp, 0o600)
        os.replace(tmp, dest / name)
        done += 1
    return done


def cmd_bootstrap(args, core, run=subprocess.run, dest: Path | None = None) -> int:
    dest = dest or keys_dir()
    if not os.environ.get("BW_SESSION"):
        raise core.Fail("chybí BW_SESSION: spusť `export BW_SESSION=$(bw unlock --raw)` a příkaz zopakuj")
    _bw(["sync"], run)
    items = json.loads(_bw(["list", "items"], run) or "[]")
    rows = plan(items, dest, args.force)
    if not rows:
        raise core.Fail("v Bitwardenu není žádná příloha AuthKey_*.p8; nahraj klíče jako přílohy položky")
    mark = {"new": "stáhnu  ", "replace": "přepíšu ", "ok": "ok      "}
    for state, name, _, _ in rows:
        print(f"  {mark[state]} Apple/_Keys/{name}")
    todo = sum(1 for r in rows if r[0] != "ok")
    if not args.apply:
        print(f"dry run: {todo} ke stažení z {len(rows)}; naostro --apply")
        return 0
    n = download(rows, dest, run)
    print(f"staženo {n} klíčů do Apple/_Keys (chmod 600)")
    return 0


def register(sub, core) -> dict:
    p = sub.add_parser("bootstrap-machine", help="klíče z Bitwardenu na tento stroj (spouští Olin)")
    p.add_argument("--apply", action="store_true", help="opravdu stáhnout")
    p.add_argument("--force", action="store_true", help="přepsat klíče, které už na disku jsou")
    return {"bootstrap-machine": lambda a: cmd_bootstrap(a, core)}
