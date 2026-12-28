"""Lazy access to the GMP meal-plan library (dms_ml.meal_plan, imported in-process - no ML microservice).

Install the ML repository as a package (pyproject.toml there; runtime dependency: pydantic only) or put it on
PYTHONPATH. If it is missing the rest of the backend keeps working and the meal-plan routes answer 503.
"""
from __future__ import annotations

from types import SimpleNamespace


class LibraryUnavailable(RuntimeError):
    """dms_ml.meal_plan cannot be imported in this process."""


_cached: SimpleNamespace | None = None


def ml() -> SimpleNamespace:
    global _cached
    if _cached is None:
        try:
            from dms_ml.meal_plan import (assessment, catalogue, category_rules, contracts, generator, policy,
                                          replacement, target_protocol, templates, validator)
        except ImportError as exc:
            raise LibraryUnavailable(f"the meal-plan library is not installed: {exc.name}") from None
        _cached = SimpleNamespace(contracts=contracts, generator=generator, validator=validator, assessment=assessment,
                                  catalogue=catalogue, templates=templates, policy=policy, replacement=replacement,
                                  category_rules=category_rules, target_protocol=target_protocol)
    return _cached


def available() -> bool:
    try:
        ml()
        return True
    except LibraryUnavailable:
        return False
