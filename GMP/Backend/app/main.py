"""Run with:  uvicorn app.main:app --host 0.0.0.0 --port 8000   (from the backend/ folder)"""

import os
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse

from .routers import alerts, auth, caregivers, chat, doctor_links, glucose, gmp, gmp_meal_plans, gmp_plan_requests, reminders

app = FastAPI(title="DMS Backend")

# The Patient App on Chrome (`flutter run -d chrome`, a different localhost port every run) calls this API from
# another origin, so the browser needs CORS permission (GMP meal plans). Never "*": only explicit origins
# (DMS_CORS_ORIGINS, comma-separated) and a regex (DMS_CORS_ORIGIN_REGEX; default: localhost / 127.0.0.1 on any port,
# for development - set both for a hosted web app, or set the regex to an empty value to disable it). No
# credentials: requests authenticate with an Authorization bearer header, not cookies.
_LOCAL_ORIGINS = r"^https?://(localhost|127\.0\.0\.1)(:\d+)?$"
app.add_middleware(
    CORSMiddleware,
    allow_origins=[o.strip() for o in os.environ.get("DMS_CORS_ORIGINS", "").split(",") if o.strip()],
    allow_origin_regex=os.environ.get("DMS_CORS_ORIGIN_REGEX", _LOCAL_ORIGINS) or None,
    allow_credentials=False,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
    allow_headers=["Authorization", "Content-Type"],
    # browser clients (dashboard, web app) must be able to read how long to wait after a 429
    expose_headers=["Retry-After"],
)

for r in (auth, glucose, alerts, reminders, chat, caregivers, gmp, gmp_plan_requests, doctor_links, gmp_meal_plans):
    app.include_router(r.router)


@app.middleware("http")
async def gmp_request_log(request, call_next):
    """Operational log line for every /gmp request: method, ROUTE TEMPLATE (never the concrete path, which can contain
    ids), status and duration. No headers, bodies, tokens or patient data are logged."""
    if not request.url.path.startswith("/gmp/"):
        return await call_next(request)
    import logging
    import time
    t0 = time.perf_counter()
    status_code = 500
    try:
        response = await call_next(request)
        status_code = response.status_code
        return response
    finally:
        route = request.scope.get("route")
        logging.getLogger("gmp.requests").info("method=%s route=%s status=%d ms=%.0f", request.method,
                                               getattr(route, "path", "unmatched"), status_code,
                                               (time.perf_counter() - t0) * 1000)

_PORTAL = Path(__file__).parent / "static" / "portal.html"


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/portal", include_in_schema=False)
def portal():
    """Web page for doctors (reply to patients) and caregivers (invitations and alerts)."""
    return FileResponse(_PORTAL)
