"""Shared plumbing: API request plans, ASC token via scripts/asc-provision.py, Google OAuth."""
from __future__ import annotations

import base64
import importlib.machinery
import importlib.util
import json
import os
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path

DIST_ROOT = Path(__file__).resolve().parent.parent
ASC_API = "https://api.appstoreconnect.apple.com"
PLAY_API = "https://androidpublisher.googleapis.com/androidpublisher/v3"

# Owner's literal words that unlock store submission (shared/stores.md, Prompts/07 §B).
OWNER_WORDS = "vydej do obchodu"


@dataclass
class Req:
    """One planned API call. {placeholders} in path are resolved at apply time."""
    api: str          # "asc" | "play"
    method: str
    path: str
    body: dict | None = None
    note: str = ""
    save: dict = field(default_factory=dict)   # placeholder -> JSON path in the response

    def line(self) -> str:
        b = f" {json.dumps(self.body, ensure_ascii=False)}" if self.body is not None else ""
        n = f"   # {self.note}" if self.note else ""
        return f"{self.api:<4} {self.method:<6} {self.path}{b}{n}"


def print_plan(reqs: list[Req]) -> None:
    for r in reqs:
        print(r.line())
    print(f"dry run: {len(reqs)} požadavků; naostro --apply")


def load_script(name: str):
    """Import scripts/<name>.py (hyphenated file names) without running main()."""
    path = DIST_ROOT / "scripts" / f"{name}.py"
    loader = importlib.machinery.SourceFileLoader(name.replace("-", "_"), str(path))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


# Per-machine identifiers (gitignored under /Apple/): KEY=value lines, no secrets.
MACHINE_ENV = DIST_ROOT / "Apple" / "_Keys" / "distctl.env"


def machine_env() -> dict:
    out = {}
    if MACHINE_ENV.is_file():
        for line in MACHINE_ENV.read_text().splitlines():
            k, sep, v = line.strip().partition("=")
            if sep and not k.startswith("#"):
                out[k.strip()] = v.strip().strip('"')
    return out


def asc_client():
    """ASC client from scripts/asc-provision.py. Key id and issuer come from the environment
    (set by bootstrap-machine); openssl reads the .p8, this process never does."""
    local = machine_env()
    kid = os.environ.get("DISTCTL_ASC_KEY_ID") or local.get("DISTCTL_ASC_KEY_ID")
    iss = os.environ.get("DISTCTL_ASC_ISSUER") or local.get("DISTCTL_ASC_ISSUER")
    if not kid or not iss:
        raise RuntimeError(f"chybí DISTCTL_ASC_KEY_ID / DISTCTL_ASC_ISSUER: zapiš je do {MACHINE_ENV.relative_to(DIST_ROOT)} "
                           "(klíč ASO App Manager, App Store Connect → Users and Access → Integrations)")
    key = os.environ.get("DISTCTL_ASC_KEY") or str(DIST_ROOT / "Apple" / "_Keys" / f"AuthKey_{kid}.p8")
    prov = load_script("asc-provision")
    return prov, prov.ASC(prov.token(key, kid, iss))


def google_token(sa_file: str, scope: str = "https://www.googleapis.com/auth/androidpublisher") -> str:
    """OAuth access token for a service account (RS256 JWT signed by openssl). Never printed."""
    sa = json.loads(Path(sa_file).read_text())
    b64 = lambda b: base64.urlsafe_b64encode(b).rstrip(b"=").decode()
    now = int(time.time())
    head = b64(json.dumps({"alg": "RS256", "typ": "JWT"}).encode())
    claim = b64(json.dumps({"iss": sa["client_email"], "scope": scope, "aud": sa["token_uri"],
                            "iat": now, "exp": now + 3600}).encode())
    keyfile = Path(os.environ.get("TMPDIR", "/tmp")) / f"distctl-{os.getpid()}.pem"
    keyfile.write_text(sa["private_key"])
    keyfile.chmod(0o600)
    try:
        sig = subprocess.run(["openssl", "dgst", "-sha256", "-sign", str(keyfile)],
                             input=f"{head}.{claim}".encode(), capture_output=True, check=True).stdout
    finally:
        keyfile.unlink(missing_ok=True)
    data = urllib.parse.urlencode({"grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer",
                                   "assertion": f"{head}.{claim}.{b64(sig)}"}).encode()
    return json.load(urllib.request.urlopen(sa["token_uri"], data=data, timeout=30))["access_token"]


def _dig(obj, path: str):
    for part in path.split("."):
        obj = obj[int(part)] if isinstance(obj, list) else obj[part]
    return obj


def execute(reqs: list[Req], asc_jwt_headers: dict | None, play_token: str | None) -> dict:
    """Run a plan in order, resolving {placeholders} from earlier responses. Not run in tests."""
    ctx: dict[str, str] = {}
    for r in reqs:
        path = r.path.format(**ctx)
        if r.api == "asc":
            url, headers = ASC_API + path, dict(asc_jwt_headers or {})
        else:
            url, headers = PLAY_API + path, {"Authorization": f"Bearer {play_token}",
                                             "Content-Type": "application/json"}
        data = json.dumps(r.body).encode() if r.body is not None else None
        req = urllib.request.Request(url, data=data, method=r.method, headers=headers)
        try:
            raw = urllib.request.urlopen(req, timeout=60).read()
        except urllib.error.HTTPError as e:
            raise RuntimeError(f"{r.api} {r.method} {path}: HTTP {e.code}") from None
        resp = json.loads(raw) if raw else {}
        for name, jpath in r.save.items():
            ctx[name] = str(_dig(resp, jpath))
        print(f"ok   {r.method} {path}")
    return ctx
