"""Opt-in dependency installs for repo mode, kept fast and as safe as practical.

  * pre-built wheels only (--only-binary :all:): nothing is compiled and no setup.py runs
  * at most MAX_PACKAGES requested packages and INSTALL_TIMEOUT seconds
  * installed into a cache folder keyed by the exact requirement list, so a repeat run is instant
  * uses `uv` when available (much faster), otherwise pip
  * runs with an empty environment, so API keys are never visible to the installer
"""

from __future__ import annotations

import hashlib
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

from .repo import RepoError

MAX_PACKAGES = 8
INSTALL_TIMEOUT = 120
CACHE = Path(os.environ.get("FOUREYES_CACHE", Path.home() / ".cache" / "foureyes" / "deps"))

# import name -> distribution name, for the common cases where they differ
IMPORT_TO_DIST = {
    "sklearn": "scikit-learn", "yaml": "pyyaml", "cv2": "opencv-python-headless", "PIL": "pillow",
    "bs4": "beautifulsoup4", "dateutil": "python-dateutil", "dotenv": "python-dotenv",
    "attr": "attrs", "google": "protobuf", "jwt": "pyjwt", "Crypto": "pycryptodome",
}
NEVER_INSTALL = {"pytest", "pytest-cov", "coverage", "_pytest"}
_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*(\[[A-Za-z0-9,._-]+\])?([<>=!~]=?[A-Za-z0-9.*+!-]+(,[<>=!~]=?[A-Za-z0-9.*+!-]+)*)?$")


def requirements_for(declared: list[str], missing_imports: list[str]) -> list[str]:
    """Prefer what the repo declares; otherwise map the imports we found to package names."""
    reqs = declared or [IMPORT_TO_DIST.get(m, m) for m in missing_imports]
    clean = []
    for r in reqs:
        r = r.strip()
        base = re.split(r"[<>=!~\[]", r)[0].lower()
        if not r or base in NEVER_INSTALL:
            continue
        if not _NAME_RE.match(r):  # refuse URLs, paths, options like --index-url
            raise RepoError(f"Refusing an unusual requirement: {r!r}. Only plain package names are installed.")
        clean.append(r)
    if len(clean) > MAX_PACKAGES:
        raise RepoError(f"The repo needs {len(clean)} packages; repo mode installs at most {MAX_PACKAGES}.")
    return sorted(set(clean))


def install(reqs: list[str]) -> tuple[Path, bool]:
    """Install wheels into a cached folder. Returns (path to add to PYTHONPATH, was_cached)."""
    key = hashlib.sha256(("\n".join(reqs) + sys.version).encode()).hexdigest()[:16]
    target = CACHE / key
    if (target / ".complete").exists():
        return target, True
    shutil.rmtree(target, ignore_errors=True)
    target.mkdir(parents=True, exist_ok=True)
    uv = shutil.which("uv")
    if uv:
        cmd = [uv, "pip", "install", "--quiet", "--only-binary", ":all:", "--target", str(target),
               "--python", sys.executable, *reqs]
    else:
        cmd = [sys.executable, "-m", "pip", "install", "--quiet", "--only-binary=:all:", "--target", str(target),
               "--disable-pip-version-check", *reqs]
    env = {"PATH": os.environ.get("PATH", ""), "HOME": str(CACHE)}
    for proxy in ("HTTPS_PROXY", "https_proxy", "HTTP_PROXY", "http_proxy", "SSL_CERT_FILE",
                  "REQUESTS_CA_BUNDLE", "UV_NATIVE_TLS", "PIP_CERT"):
        if proxy in os.environ:  # needed behind corporate proxies; contains no secrets of ours
            env[proxy] = os.environ[proxy]
    try:
        proc = subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=INSTALL_TIMEOUT)
    except subprocess.TimeoutExpired as exc:
        shutil.rmtree(target, ignore_errors=True)
        raise RepoError(f"Installing {', '.join(reqs)} took longer than {INSTALL_TIMEOUT} s.") from exc
    if proc.returncode != 0:
        shutil.rmtree(target, ignore_errors=True)
        err = (proc.stderr or proc.stdout).strip().splitlines()
        hint = next((ln for ln in err if "only-binary" in ln.lower() or "no matching" in ln.lower()
                     or "not find" in ln.lower()), err[-1] if err else "unknown error")
        raise RepoError(f"Could not install {', '.join(reqs)} as pre-built wheels: {hint[:300]}")
    (target / ".complete").write_text("\n".join(reqs))
    return target, False
