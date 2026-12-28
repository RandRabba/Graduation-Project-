"""Runs the GMP <-> DMS System Backend integration test against LOCAL working copies only.

    python integration/run_dms_integration.py --dms-dir <DMS>/backend --ml-dir <ML repo> --out <folder outside repos>

1. Checks the paths: this GMP Backend (the folder of this file), the DMS backend/ folder (must contain the GMP
   patient-data endpoint and its own .venv), the ML repository (dms_ml).
2. Generates a random, test-only service secret (never written to disk) and passes it through the process environment
   to both sides: DMS_GMP_SERVICE_SECRET (GMP) and GMP_SERVICE_SECRET (DMS). No .env file is created or changed.
3. Starts the DMS test instance (integration/dms_test_server.py) with the DMS .venv - REAL DMS code, in-memory store,
   test tokens, no Firebase, 127.0.0.1 only - and waits until it is ready.
4. Runs tests/test_gmp_dms_integration.py (REAL GMP app and REAL SystemBackendClient -> the DMS instance over HTTP).
5. Stops the DMS instance (always). Exit code = the test run's.
Logs and the latency report go to --out (keep it outside the repositories).
"""
from __future__ import annotations

import argparse
import os
import secrets
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

GMP_DIR = Path(__file__).resolve().parents[1]


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dms-dir", required=True)
    ap.add_argument("--ml-dir", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--slow-seconds", default="6")
    a = ap.parse_args()
    dms, ml, out = Path(a.dms_dir).resolve(), Path(a.ml_dir).resolve(), Path(a.out).resolve()
    python_dms = dms / ".venv" / "Scripts" / "python.exe"
    if not python_dms.is_file():
        python_dms = dms / ".venv" / "bin" / "python"
    checks = {
        "DMS GMP endpoint": dms / "app" / "api" / "v1" / "gmp_data.py",
        "DMS virtual environment": python_dms,
        "ML meal-plan engine": ml / "dms_ml" / "meal_plan" / "generator.py",
        "GMP System Backend client": GMP_DIR / "app" / "gmp" / "meal_plans" / "data_source.py",
    }
    for what, p in checks.items():
        if not p.is_file():
            print(f"REFUSED: {what} not found at {p}")
            return 2
    for repo in (dms, ml, GMP_DIR):
        if out.is_relative_to(repo):
            print(f"REFUSED: --out must be outside the repositories ({out} is inside {repo})")
            return 2
    out.mkdir(parents=True, exist_ok=True)

    secret = secrets.token_urlsafe(48)                     # test-only, lives only in these processes
    port = free_port()
    url = f"http://127.0.0.1:{port}"
    dms_env = {**os.environ, "GMP_SERVICE_SECRET": secret, "DMS_GMP_INTEGRATION_TEST": "1",
               "DMS_IT_SLOW_SECONDS": a.slow_seconds, "PYTHONDONTWRITEBYTECODE": "1"}
    log = open(out / "dms_test_instance.log", "w", encoding="utf-8")
    proc = subprocess.Popen([str(python_dms), "-B", str(GMP_DIR / "integration" / "dms_test_server.py"),
                             "--dms-dir", str(dms), "--port", str(port)],
                            cwd=str(dms), env=dms_env, stdout=log, stderr=subprocess.STDOUT)
    try:
        for _ in range(240):                               # the DMS app imports take a while
            if proc.poll() is not None:
                print(f"DMS test instance exited early (code {proc.returncode}); see {out / 'dms_test_instance.log'}")
                return 2
            try:
                urllib.request.urlopen(f"{url}/health", timeout=1)
                break
            except (urllib.error.URLError, OSError):
                time.sleep(0.5)
        else:
            print("DMS test instance did not become ready")
            return 2
        log.flush()
        banner = (out / "dms_test_instance.log").read_text(encoding="utf-8")
        if f"dms_dir={dms}" not in banner:
            print("REFUSED: the DMS test instance did not report the expected DMS folder")
            return 2
        gmp_env = {**os.environ, "DMS_INTEGRATION_URL": url, "DMS_GMP_SERVICE_SECRET": secret,
                   "DMS_INTEGRATION_EXPECTED_DMS_DIR": str(dms), "DMS_INTEGRATION_EXPECTED_ML_DIR": str(ml),
                   "DMS_INTEGRATION_REPORT": str(out / "latency_report.json"), "PYTHONPATH": str(ml),
                   "PYTHONDONTWRITEBYTECODE": "1"}
        gmp_env.pop("DMS_SYSTEM_BACKEND_URL", None)
        gmp_env.pop("DMS_GMP_CATALOGUE_PATH", None)        # production engine config exactly as in production
        gmp_env.pop("DMS_GMP_CATALOGUE_SHA256", None)
        result = subprocess.run([sys.executable, "-B", "-m", "pytest", "-p", "no:cacheprovider", "-v",
                                 "tests/test_gmp_dms_integration.py"], cwd=str(GMP_DIR), env=gmp_env)
        return result.returncode
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=15)
        except subprocess.TimeoutExpired:
            proc.kill()
        log.close()


if __name__ == "__main__":
    sys.exit(main())
