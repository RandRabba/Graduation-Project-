"""CORS for the Patient App on Chrome (Flutter web). Regression: the GMP backend answered a browser preflight with 405
and no CORS headers, so a Flutter WEB build could not call the meal-plan API at all (Android / iOS / desktop are not
affected: CORS is a browser rule). Defaults: localhost / 127.0.0.1 on any port; never "*"; no credentials."""
from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def preflight(origin, path="/gmp/meal-plans/active", method="GET"):
    return client.options(path, headers={"Origin": origin, "Access-Control-Request-Method": method,
                                         "Access-Control-Request-Headers": "authorization,content-type"})


def test_local_flutter_web_origins_may_call_the_meal_plan_api():
    for origin in ("http://localhost:53001", "http://127.0.0.1:61234", "http://localhost"):
        r = preflight(origin)
        assert r.status_code == 200, origin
        assert r.headers["access-control-allow-origin"] == origin            # echoed, never "*"
        assert "authorization" in r.headers["access-control-allow-headers"].lower()
        assert "access-control-allow-credentials" not in r.headers
    r = preflight("http://localhost:53001", path="/gmp/meal-plans", method="POST")
    assert r.status_code == 200 and "POST" in r.headers["access-control-allow-methods"]


def test_foreign_origins_are_not_allowed():
    for origin in ("https://evil.example", "http://localhost.evil.example", "http://192.168.1.10:8080"):
        r = preflight(origin)
        assert "access-control-allow-origin" not in r.headers, origin


def test_simple_requests_get_the_header_only_for_allowed_origins():
    assert client.get("/health", headers={"Origin": "http://localhost:53001"}).headers[
        "access-control-allow-origin"] == "http://localhost:53001"
    assert "access-control-allow-origin" not in client.get("/health", headers={"Origin": "https://evil.example"}).headers
