"""Browsers may call the API from the dashboard and from the Patient App on Chrome."""

import pytest

URL = "/api/v1/link-codes/redeem"


def preflight(client, origin):
    return client.options(
        URL,
        headers={
            "Origin": origin,
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "authorization,content-type",
        },
    )


@pytest.mark.parametrize(
    "origin",
    [
        "http://127.0.0.1:5500",  # the dashboard on Live Server
        "http://localhost:51873",  # flutter run -d chrome (random port)
        "http://127.0.0.1:8080",
    ],
)
def test_local_pages_may_call_the_api(client, origin):
    r = preflight(client, origin)
    assert r.status_code == 200
    assert r.headers["access-control-allow-origin"] == origin


@pytest.mark.parametrize(
    "origin",
    [
        "https://evil.example",
        "http://localhost.evil.example:3000",
        "http://127.0.0.1.evil.example",
        "http://evil.example/localhost:3000",
    ],
)
def test_other_sites_may_not(client, origin):
    r = preflight(client, origin)
    assert r.status_code == 400
    assert "access-control-allow-origin" not in r.headers
