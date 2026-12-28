"""How the glucose forecast client reaches the ML service: a small replaceable transport.

    Transport.send(TransportRequest) -> TransportResponse      raises TransportTimeout / TransportConnectionError /
                                                               TransportResponseTooLarge
    HttpxTransport(base_url, connect_timeout_seconds=..., read_timeout_seconds=...)   the real HTTP transport

The client (client.py) only talks to a ``Transport``; tests give it a fake (tests/ml_client_fakes.py), so no test
needs a running ML server. A transport moves bytes and reports transport failures; it never interprets the answer.

HttpxTransport:
* explicit connect / read / write / pool timeouts; no retries (httpx does not retry, and nothing here does);
* redirects are NOT followed (a 3xx is returned as it is; the client treats it as an integration defect);
* ``trust_env=False``: proxy variables and .netrc are ignored, so the API key can never be sent through a proxy;
* plain ``http`` only to a loopback host (127.0.0.1, localhost, ::1); any other host needs ``https`` (the API key
  must not travel unencrypted over a network). No TLS, certificate or deployment setup is part of this stage;
* the answer is read up to ``max_response_bytes`` (an A1 answer is about 1.5 KB); more is refused.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Literal, Mapping, Protocol
from urllib.parse import urlsplit

import httpx

logging.getLogger("httpx").setLevel(logging.WARNING)          # request lines are never logged
logging.getLogger("httpcore").setLevel(logging.WARNING)

LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})
DEFAULT_MAX_RESPONSE_BYTES = 256 * 1024


@dataclass(frozen=True)
class TransportRequest:
    method: str
    path: str                                                   # e.g. /api/v1/glucose/fasting/predict
    headers: Mapping[str, str] = field(repr=False)              # holds the API key: never shown
    body: bytes = field(repr=False)                             # holds glucose readings: never shown

    def __repr__(self) -> str:
        return (f"TransportRequest(method={self.method!r}, path={self.path!r}, headers=<{len(self.headers)} hidden>, "
                f"body=<{len(self.body)} bytes>)")


@dataclass(frozen=True)
class TransportResponse:
    status: int
    headers: Mapping[str, str]                                  # names in lower case
    body: bytes = field(repr=False)

    def __post_init__(self):
        object.__setattr__(self, "headers", MappingProxyType({k.lower(): v for k, v in self.headers.items()}))


class TransportError(Exception):
    """The exchange with the ML service failed below HTTP; there is no answer to interpret."""


class TransportTimeout(TransportError):
    """``phase``: connect (nothing was sent), write (sending the body), read (sent, waiting for the answer), pool."""

    def __init__(self, phase: Literal["connect", "write", "read", "pool"]):
        super().__init__(f"timed out ({phase})")
        self.phase = phase


class TransportConnectionError(TransportError):
    """``stage``: connect (the service could not be reached) or exchange (the connection failed after it opened)."""

    def __init__(self, stage: Literal["connect", "exchange"]):
        super().__init__(f"connection failed ({stage})")
        self.stage = stage


class TransportResponseTooLarge(TransportError):
    def __init__(self, limit: int):
        super().__init__(f"answer larger than {limit} bytes")
        self.limit = limit


class Transport(Protocol):
    def send(self, request: TransportRequest) -> TransportResponse: ...


def normalise_base_url(base_url: str) -> str:
    """``scheme://host[:port]`` of the ML service; ValueError when it is not acceptable (see the module docstring)."""
    if not isinstance(base_url, str) or not base_url.strip():
        raise ValueError("the ML service base URL is not set")
    try:
        parts = urlsplit(base_url.strip())
        port = parts.port
    except ValueError:
        raise ValueError("the ML service base URL is not a valid URL") from None
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise ValueError("the ML service base URL must be http(s)://host[:port]")
    if parts.username is not None or parts.password is not None:
        raise ValueError("the ML service base URL must not contain credentials")
    if parts.query or parts.fragment or parts.path not in ("", "/"):
        raise ValueError("the ML service base URL must not contain a path, query or fragment")
    if parts.scheme == "http" and parts.hostname.lower() not in LOOPBACK_HOSTS:
        raise ValueError("plain http is only allowed to a loopback host; use https for any other host")
    host = f"[{parts.hostname}]" if ":" in parts.hostname else parts.hostname
    return f"{parts.scheme}://{host}" + (f":{port}" if port is not None else "")


class HttpxTransport:
    def __init__(self, base_url: str, *, connect_timeout_seconds: float, read_timeout_seconds: float,
                 max_response_bytes: int = DEFAULT_MAX_RESPONSE_BYTES, http_client: httpx.Client | None = None):
        if not (connect_timeout_seconds > 0 and read_timeout_seconds > 0):
            raise ValueError("timeouts must be positive")
        self.base_url = normalise_base_url(base_url)
        self.timeout = httpx.Timeout(connect=connect_timeout_seconds, read=read_timeout_seconds,
                                     write=read_timeout_seconds, pool=connect_timeout_seconds)
        self.max_response_bytes = max_response_bytes
        self._client = http_client or httpx.Client(timeout=self.timeout, follow_redirects=False, trust_env=False)

    def __repr__(self) -> str:
        return f"HttpxTransport(base_url={self.base_url!r})"

    def send(self, request: TransportRequest) -> TransportResponse:
        try:
            with self._client.stream(request.method, self.base_url + request.path, headers=dict(request.headers),
                                     content=request.body, timeout=self.timeout, follow_redirects=False) as answer:
                body = bytearray()
                for chunk in answer.iter_bytes():
                    body += chunk
                    if len(body) > self.max_response_bytes:
                        raise TransportResponseTooLarge(self.max_response_bytes)
                headers = {name.lower(): answer.headers[name] for name in answer.headers.keys()}
                return TransportResponse(answer.status_code, headers, bytes(body))
        except httpx.ConnectTimeout:
            raise TransportTimeout("connect") from None
        except httpx.WriteTimeout:
            raise TransportTimeout("write") from None
        except httpx.PoolTimeout:
            raise TransportTimeout("pool") from None
        except httpx.TimeoutException:                          # ReadTimeout and any other timeout
            raise TransportTimeout("read") from None
        except httpx.ConnectError:
            raise TransportConnectionError("connect") from None
        except httpx.HTTPError:                                 # dropped connection, protocol error, ...
            raise TransportConnectionError("exchange") from None

    def close(self) -> None:
        self._client.close()
