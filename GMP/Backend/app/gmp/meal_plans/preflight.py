"""Start-up configuration check of the GMP meal-plan service (operations tool; reads the environment only).

    python -m app.gmp.meal_plans.preflight [--development]

Production mode (the default) applies the deployment rules of DEPLOYMENT.md; --development only checks that what is
set is well formed. The report is JSON: {"mode", "ok", "errors": [...], "warnings": [...], "activation": {...}}. Exit
status 1 when there is any error. Secret VALUES are never printed - only the variable names and what is wrong.

The check changes nothing and contacts nothing (no Firestore, no System Backend, no Firebase).
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import re
import sys
from urllib.parse import urlparse

from . import rate_limit

PINNED = (
    ("catalogue", "DMS_GMP_CATALOGUE_PATH", "DMS_GMP_CATALOGUE_SHA256"),
    ("template_registry", "DMS_GMP_TEMPLATE_REGISTRY_PATH", "DMS_GMP_TEMPLATE_REGISTRY_SHA256"),
    ("policy", "DMS_GMP_POLICY_PATH", "DMS_GMP_POLICY_SHA256"),
    ("category_rules", "DMS_GMP_CATEGORY_RULES_PATH", "DMS_GMP_CATEGORY_RULES_SHA256"),
    ("target_protocol", "DMS_GMP_TARGET_PROTOCOL_PATH", "DMS_GMP_TARGET_PROTOCOL_SHA256"),
)
REQUIRED_FOR_GENERATION = ("catalogue", "template_registry", "policy")
_HEX64 = re.compile(r"^[0-9a-f]{64}$")
_LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1", "0.0.0.0"}


def _sha256(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 16), b""):
            h.update(chunk)
    return h.hexdigest()


def _ml_available() -> bool:
    try:
        return importlib.util.find_spec("dms_ml.meal_plan") is not None
    except (ImportError, ValueError):
        return False


def check(env: dict[str, str] | None = None, production: bool = True) -> dict:
    env = dict(os.environ if env is None else env)
    errors: list[str] = []
    warnings: list[str] = []

    def get(name: str) -> str:
        return (env.get(name) or "").strip()

    # demo mode must never run in production
    if production and get("DMS_GMP_DEMO_MODE"):
        errors.append("DMS_GMP_DEMO_MODE is set: the synthetic demo must not run in production")

    # identity and storage
    if production and not get("DMS_FIREBASE_PROJECT_ID"):
        errors.append("DMS_FIREBASE_PROJECT_ID is not set: Firebase ID tokens cannot be verified")
    creds = get("DMS_FIREBASE_CREDENTIALS")
    if creds and not os.path.isfile(creds):
        errors.append("DMS_FIREBASE_CREDENTIALS names a file that does not exist")
    elif production and not creds:
        errors.append("DMS_FIREBASE_CREDENTIALS is not set: the service would use local SQLite, not Firestore")

    # the in-process ML library (the meal-plan engine) must be importable
    if not _ml_available():
        errors.append("the ML meal-plan library (dms_ml.meal_plan) is not importable: install the authoritative ML "
                      "repository as a package or put it on PYTHONPATH")

    # storage: in production Firestore only; a SQLite path next to Firestore credentials is a leftover
    if production and creds and get("DMS_SQLITE_PATH"):
        warnings.append("DMS_SQLITE_PATH is set although Firestore is configured: it is ignored; remove it")

    # System Backend link
    url = get("DMS_SYSTEM_BACKEND_URL")
    if not url:
        (errors if production else warnings).append(
            "DMS_SYSTEM_BACKEND_URL is not set: patient data and doctor links are unavailable (503)")
    else:
        u = urlparse(url)
        if u.scheme not in ("http", "https") or not u.netloc:
            errors.append("DMS_SYSTEM_BACKEND_URL is not an http(s) URL")
        elif production and (u.scheme != "https" or (u.hostname or "") in _LOCAL_HOSTS):
            errors.append("DMS_SYSTEM_BACKEND_URL must be an https URL of a non-local host in production")

    # service-to-service secret
    secret = env.get("DMS_GMP_SERVICE_SECRET") or ""
    if len(secret) < 32:
        (errors if production or secret else warnings).append(
            "DMS_GMP_SERVICE_SECRET is missing or shorter than 32 characters")
    elif secret in {env.get("DMS_JWT_SECRET"), env.get("DMS_GMP_AUTH_KEY")}:
        errors.append("DMS_GMP_SERVICE_SECRET must differ from DMS_JWT_SECRET and DMS_GMP_AUTH_KEY")

    # rate limits
    raw = env.get(rate_limit.ENV)
    try:
        limits = rate_limit.parse(raw)
        if limits is None and production:
            errors.append(f"{rate_limit.ENV}=off: rate limiting must stay on in production")
    except ValueError as exc:
        errors.append(str(exc))

    # Firestore operation timeout
    t = get("DMS_GMP_FIRESTORE_TIMEOUT_SECONDS")
    if t:
        try:
            if not 0 < float(t) <= 120:
                errors.append("DMS_GMP_FIRESTORE_TIMEOUT_SECONDS must be in (0, 120] seconds")
        except ValueError:
            errors.append("DMS_GMP_FIRESTORE_TIMEOUT_SECONDS must be a number of seconds")

    # CORS
    origins = [o.strip() for o in get("DMS_CORS_ORIGINS").split(",") if o.strip()]
    for o in origins:
        p = urlparse(o)
        if o == "*" or "*" in o:
            errors.append("DMS_CORS_ORIGINS must list explicit origins, never '*'")
        elif p.scheme not in ("http", "https") or not p.netloc or p.path not in ("", "/"):
            errors.append(f"DMS_CORS_ORIGINS entry is not an origin (scheme://host[:port]): {o!r}")
        elif production and p.scheme != "https":
            errors.append(f"DMS_CORS_ORIGINS must use https in production: {o!r}")
    if "DMS_CORS_ORIGIN_REGEX" in env:
        rx = env["DMS_CORS_ORIGIN_REGEX"]
        if rx:
            try:
                re.compile(rx)
            except re.error:
                errors.append("DMS_CORS_ORIGIN_REGEX is not a valid regular expression")
            if rx in (".*", "^.*$", ".+"):
                errors.append("DMS_CORS_ORIGIN_REGEX allows every origin")
    elif production:
        warnings.append("DMS_CORS_ORIGIN_REGEX is unset: the development default (localhost origins) stays active; "
                        "set it to an empty value in production")

    # pinned clinical inputs (activation): path + sha256 come together and must match the file
    activation = {}
    for name, pvar, svar in PINNED:
        path, sha = get(pvar), get(svar).lower()
        if not path and not sha:
            activation[name] = "not pinned"
            continue
        if not (path and sha):
            errors.append(f"{pvar} and {svar} must be set together")
            activation[name] = "invalid"
        elif not _HEX64.match(sha):
            errors.append(f"{svar} is not a SHA-256 (64 hex characters)")
            activation[name] = "invalid"
        elif not os.path.isfile(path):
            errors.append(f"{pvar} names a file that does not exist")
            activation[name] = "invalid"
        elif _sha256(path) != sha:
            errors.append(f"{pvar}: the file does not match {svar}")
            activation[name] = "invalid"
        else:
            activation[name] = "pinned (registration is checked by the service at generation time)"
    if any(activation[n] == "not pinned" for n in REQUIRED_FOR_GENERATION):
        warnings.append("not every required release input is pinned (catalogue, template registry, policy): every "
                        "generation request will be refused until a release is pinned")
    if activation["target_protocol"] == "not pinned":
        warnings.append("no target protocol is pinned: targets must be entered for each patient")

    if production and not get("DMS_JWT_SECRET"):
        warnings.append("DMS_JWT_SECRET is unset: the legacy routes fall back to a local secret file")

    return {"mode": "production" if production else "development", "ok": not errors, "errors": errors,
            "warnings": warnings, "activation": activation}


def main(argv: list[str]) -> int:
    if argv not in ([], ["--development"]):
        print(__doc__.split("\n\n")[1])
        return 2
    report = check(production=not argv)
    print(json.dumps(report, indent=1))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
