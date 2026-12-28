"""The ML service's contract 1.0 JSON schemas (A1 only), their hash check, and a strict validator.

Decision D-06: the contract is transferred as the ML service's own versioned JSON schemas, verified by hash; the two
backends share no runtime code or package.

Source of the files in ``contract_v1_0/`` (copied byte for byte, not edited):
``diabetes_ml_dataset/docs/glucose_forecast/schemas/<Name>.schema.json`` in the ML repository, exported there from
``dms_ml/glucose_forecast/contracts.py`` (contract version 1.0). Only the three files A1 needs are copied; A2 (CGM)
is deferred (D-02).

Hash check: :data:`APPROVED_SCHEMA_SHA256` pins the SHA-256 of each file. The digest is taken after turning CRLF into
LF (this repository has no ``.gitattributes`` and Git may convert line endings on Windows checkouts); the source files
use LF only, so the pinned values equal the plain SHA-256 of the ML repository's files. A file whose digest differs
is refused (:class:`SchemaIntegrityError`): a new contract needs a reviewed change of the files AND the pins.

Validator: the backend has no JSON Schema library, and installing one was not authorised, so this module validates
the SUBSET of JSON Schema the three files use (:data:`SUPPORTED_KEYWORDS`). Loading refuses any schema that uses
another keyword, so a future schema can never be half-checked. Two deliberate strictnesses beyond plain JSON Schema:
``format: date-time`` is asserted (RFC 3339 with an explicit offset, as the contract requires), and ``pattern`` is
matched with ASCII-only classes and ``$`` meaning end of text (ECMA-262 semantics, which JSON Schema specifies).

Error messages name only the JSON path and the failed keyword, never the value: request bodies hold glucose readings.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
from datetime import datetime
from functools import lru_cache
from pathlib import Path
from typing import Any

CONTRACT_VERSION = "1.0"
SCHEMA_DIR = Path(__file__).resolve().parent / "contract_v1_0"
SOURCE_DESCRIPTION = "diabetes_ml_dataset/docs/glucose_forecast/schemas (contract 1.0)"

APPROVED_SCHEMA_SHA256 = {
    "FastingForecastRequest": "9a8c18830298bc21bcc79b2c9b438e8b96d0500f1e77d64a749175198b1fd4fa",
    "FastingForecastResponse": "a9b6eeaf59782f49a3a42d7327eea833e9039ee5c81fe3d1b8b33cd13cace7f1",
    "ErrorResponse": "282798ace57ba4d7185f1aea28aa0945286ae308be45ee3613165b1ae900b95b",
}

SUPPORTED_KEYWORDS = frozenset({
    # checked
    "$ref", "type", "const", "enum", "pattern", "format", "minLength", "maxLength", "minimum",
    "items", "minItems", "maxItems", "properties", "required", "additionalProperties", "anyOf",
    # annotations / containers (no check of their own)
    "$defs", "title", "description", "default",
})
SUPPORTED_FORMATS = frozenset({"date-time"})
_DATE_TIME = re.compile(r"\d{4}-\d{2}-\d{2}[Tt]\d{2}:\d{2}:\d{2}(\.\d+)?([Zz]|[+-]\d{2}:\d{2})", re.ASCII)


class SchemaIntegrityError(RuntimeError):
    """A vendored schema is missing, changed, unreadable or uses an unsupported keyword."""


def schema_digest(data: bytes) -> str:
    """SHA-256 of a schema file, with CRLF turned into LF first (see the module docstring)."""
    return hashlib.sha256(data.replace(b"\r\n", b"\n")).hexdigest()


def _strict_json(data: bytes) -> Any:
    def no_constant(name):
        raise ValueError(f"non-standard JSON constant {name}")

    def no_duplicates(pairs):
        obj = {}
        for key, value in pairs:
            if key in obj:
                raise ValueError("duplicate key in JSON object")
            obj[key] = value
        return obj

    return json.loads(data.decode("utf-8"), parse_constant=no_constant, object_pairs_hook=no_duplicates)


def _check_keywords(node: Any, where: str) -> None:
    if not isinstance(node, dict):
        raise SchemaIntegrityError(f"{where}: a schema must be an object")
    unknown = set(node) - SUPPORTED_KEYWORDS
    if unknown:
        raise SchemaIntegrityError(f"{where}: unsupported keyword(s) {sorted(unknown)}")
    if "format" in node and node["format"] not in SUPPORTED_FORMATS:
        raise SchemaIntegrityError(f"{where}: unsupported format {node['format']!r}")
    if "$ref" in node and not re.fullmatch(r"#/\$defs/[A-Za-z0-9_]+", node["$ref"]):
        raise SchemaIntegrityError(f"{where}: only local '#/$defs/...' references are supported")
    for group in ("properties", "$defs"):
        for name, child in node.get(group, {}).items():
            _check_keywords(child, f"{where}/{group}/{name}")
    if "items" in node:
        _check_keywords(node["items"], f"{where}/items")
    for i, child in enumerate(node.get("anyOf", [])):
        _check_keywords(child, f"{where}/anyOf/{i}")
    extra = node.get("additionalProperties", False)
    if extra is not False:
        if extra is True:
            raise SchemaIntegrityError(f"{where}: additionalProperties true is not expected in the contract")
        _check_keywords(extra, f"{where}/additionalProperties")


def load_schemas(directory: Path = SCHEMA_DIR, approved: dict[str, str] = APPROVED_SCHEMA_SHA256) -> dict[str, dict]:
    """Read, hash-check and keyword-check every approved schema; raise SchemaIntegrityError on any problem."""
    schemas = {}
    for name, expected in approved.items():
        path = directory / f"{name}.schema.json"
        try:
            data = path.read_bytes()
        except OSError:
            raise SchemaIntegrityError(f"{name}: schema file missing or unreadable") from None
        if schema_digest(data) != expected:
            raise SchemaIntegrityError(f"{name}: SHA-256 does not match the approved contract 1.0 schema")
        try:
            schema = _strict_json(data)
        except (ValueError, UnicodeDecodeError):
            raise SchemaIntegrityError(f"{name}: not valid JSON") from None
        _check_keywords(schema, name)
        schemas[name] = schema
    return schemas


@lru_cache(maxsize=1)
def approved_schemas() -> dict[str, dict]:
    """The verified schemas of this package (checked once per process)."""
    return load_schemas()


# ================================================================================================ validation
def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


_TYPE_CHECKS = {
    "object": lambda v: isinstance(v, dict),
    "array": lambda v: isinstance(v, list),
    "string": lambda v: isinstance(v, str),
    "boolean": lambda v: isinstance(v, bool),
    "null": lambda v: v is None,
    "number": _is_number,
    "integer": lambda v: _is_number(v) and float(v).is_integer(),
}


def _json_equal(a: Any, b: Any) -> bool:
    """Equality as JSON sees it: true is not 1, 1 equals 1.0."""
    if isinstance(a, bool) or isinstance(b, bool):
        return isinstance(a, bool) and isinstance(b, bool) and a == b
    if _is_number(a) or _is_number(b):
        return _is_number(a) and _is_number(b) and a == b
    return type(a) is type(b) and a == b


@lru_cache(maxsize=64)
def _compiled(pattern: str) -> re.Pattern:
    # ECMA-262: "$" (no multiline flag) is the end of the text only; Python's "$" also matches before a final "\n".
    if pattern.endswith("$") and not pattern.endswith("\\$"):
        pattern = pattern[:-1] + r"\Z"
    return re.compile(pattern, re.ASCII)


def _valid_date_time(text: str) -> bool:
    if not _DATE_TIME.fullmatch(text):
        return False
    try:
        datetime.fromisoformat(text.upper().replace("Z", "+00:00"))
    except ValueError:
        return False
    return True


def _check(node: dict, value: Any, path: str, root: dict, errors: list[str]) -> None:
    if "$ref" in node:
        _check(root["$defs"][node["$ref"].rsplit("/", 1)[1]], value, path, root, errors)
    if "type" in node:
        types = node["type"] if isinstance(node["type"], list) else [node["type"]]
        if not any(_TYPE_CHECKS[t](value) for t in types):
            errors.append(f"{path}: type")
            return
    if "const" in node and not _json_equal(value, node["const"]):
        errors.append(f"{path}: const")
    if "enum" in node and not any(_json_equal(value, option) for option in node["enum"]):
        errors.append(f"{path}: enum")
    if "anyOf" in node:
        if not any(not _errors_of(option, value, path, root) for option in node["anyOf"]):
            errors.append(f"{path}: anyOf")
    if isinstance(value, str):
        if "maxLength" in node and len(value) > node["maxLength"]:
            errors.append(f"{path}: maxLength")
        if "minLength" in node and len(value) < node["minLength"]:
            errors.append(f"{path}: minLength")
        if "pattern" in node and not _compiled(node["pattern"]).search(value):
            errors.append(f"{path}: pattern")
        if node.get("format") == "date-time" and not _valid_date_time(value):
            errors.append(f"{path}: format")
    if _is_number(value) and "minimum" in node and value < node["minimum"]:
        errors.append(f"{path}: minimum")
    if isinstance(value, list):
        if "maxItems" in node and len(value) > node["maxItems"]:
            errors.append(f"{path}: maxItems")
            return                                   # never walk an oversized array
        if "minItems" in node and len(value) < node["minItems"]:
            errors.append(f"{path}: minItems")
        if "items" in node:
            for i, item in enumerate(value):
                _check(node["items"], item, f"{path}[{i}]", root, errors)
    if isinstance(value, dict):
        properties = node.get("properties", {})
        for name in node.get("required", []):
            if name not in value:
                errors.append(f"{path}.{name}: required")
        for name, item in value.items():
            if name in properties:
                _check(properties[name], item, f"{path}.{name}", root, errors)
            elif node.get("additionalProperties", True) is False:
                errors.append(f"{path}: additionalProperties")
            elif isinstance(node.get("additionalProperties"), dict):
                _check(node["additionalProperties"], item, f"{path}.*", root, errors)


def _errors_of(node: dict, value: Any, path: str, root: dict) -> list[str]:
    errors: list[str] = []
    _check(node, value, path, root, errors)
    return errors


def validate(name: str, instance: Any) -> list[str]:
    """Problems of ``instance`` against the approved schema ``name``; empty when valid.

    Each problem is ``"<json path>: <keyword>"``; values are never included.
    """
    schema = approved_schemas()[name]
    return _errors_of(schema, instance, "$", schema)


def parse_json_strictly(data: bytes) -> Any:
    """JSON as the contract allows it: UTF-8, no NaN / Infinity literals, no duplicate keys. Raises ValueError."""
    try:
        return _strict_json(data)
    except UnicodeDecodeError:
        raise ValueError("not UTF-8") from None
    except RecursionError:
        raise ValueError("nested too deeply") from None
