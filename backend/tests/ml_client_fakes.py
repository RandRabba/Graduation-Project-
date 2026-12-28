"""Fake transport for the glucose forecast client (app/services/glucose_forecast). No HTTP server, no network,
no Firestore.

    fake = FakeTransport(recorded("ok"))                # answers with what the real ML service answered
    fake = FakeTransport(TransportTimeout("read"))      # or raises a transport failure
    client = GlucoseForecastClient(fake, TEST_KEY)
    fake.requests                                       # what the client sent

tests/fixtures/ml_glucose_a1_responses.json holds REAL answers of the ML service (contract 1.0) to SYNTHETIC
requests, recorded in-process (FastAPI TestClient, no port) with a placeholder key. ``request_timeout`` and
``internal_error`` are bodies rendered by the service's own error builders (ml_service.errors), because a slow client
or a broken engine cannot be recorded that way. Every other scenario below is built from those answers.
"""
from __future__ import annotations

import json
from collections import deque
from pathlib import Path
from typing import Callable

from app.services.glucose_forecast.transport import (TransportConnectionError, TransportRequest, TransportResponse,
                                                     TransportTimeout)

FIXTURES_PATH = Path(__file__).resolve().parent / "fixtures" / "ml_glucose_a1_responses.json"
FIXTURES = json.loads(FIXTURES_PATH.read_text(encoding="utf-8"))
TEST_KEY = "test-placeholder-ml-key-" + "0123456789abcdef" * 2        # placeholder, never a real key
JSON = {"content-type": "application/json"}


def recorded(name: str) -> TransportResponse:
    """The answer the ML service gave in scenario ``name`` (see the fixtures file)."""
    fx = FIXTURES[name]
    return TransportResponse(fx["status"], fx["headers"], fx["body"].encode("utf-8"))


def recorded_request(name: str) -> dict:
    """The synthetic request that produced ``recorded(name)``."""
    return json.loads(json.dumps(FIXTURES[name]["request"]))


def recorded_body(name: str) -> dict:
    return json.loads(FIXTURES[name]["body"])


def answer(status: int, body, headers: dict | None = None) -> TransportResponse:
    """A JSON answer built from ``body`` (dict) or raw text / bytes."""
    if isinstance(body, (dict, list)):
        body = json.dumps(body)
    data = body.encode("utf-8") if isinstance(body, str) else body
    return TransportResponse(status, {**JSON, **(headers or {})}, data)


# ---- the scenarios the task lists ---------------------------------------------------------------------------
def success():
    return recorded("ok")


def not_available():
    return recorded("not_available")


def invalid_request():
    return recorded("invalid_ambiguous_day")


def unauthorized():
    return recorded("unauthorized")


def model_unavailable():
    return recorded("model_unavailable")


def rate_limited():
    return recorded("rate_limited")                          # Retry-After: 60


def request_timeout():
    return recorded("request_timeout")                       # the service's 408


def client_timeout(phase="read"):
    return TransportTimeout(phase)                            # no answer in time


def connection_failure(stage="connect"):
    return TransportConnectionError(stage)


def malformed_json():
    return answer(200, b'{"contract_version": "1.0", "request_id": ')


def unexpected_structure():
    return answer(200, {"forecast": 120, "ok": True})


def invalid_contract_version():
    body = recorded_body("ok")
    body["contract_version"] = "2.0"
    return answer(200, body)


class FakeTransport:
    """Replays the given answers / failures in order, one per send; records every request.

    An item may be a TransportResponse, an exception (raised), or a callable(request) -> TransportResponse.
    Sending more requests than items fails the test (AssertionError): the client must not retry.
    """

    def __init__(self, *items: TransportResponse | Exception | Callable[[TransportRequest], TransportResponse]):
        self._items = deque(items)
        self.requests: list[TransportRequest] = []

    def __repr__(self) -> str:
        return "FakeTransport()"

    def send(self, request: TransportRequest) -> TransportResponse:
        self.requests.append(request)
        assert self._items, "unexpected extra request: the client must send each request exactly once"
        item = self._items.popleft()
        if isinstance(item, BaseException):
            raise item
        return item(request) if callable(item) else item
