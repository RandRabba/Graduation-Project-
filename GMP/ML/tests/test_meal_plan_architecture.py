"""Architecture guards for dms_ml.meal_plan (the GMP meal-plan library imported in-process by the GMP Backend)."""
from __future__ import annotations

import ast
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PKG = ROOT / "dms_ml" / "meal_plan"
RUNTIME = sorted(p for p in PKG.glob("*.py") if p.name != "catalogue_build.py")


def _imports(path):
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for a in node.names:
                yield a.name
        elif isinstance(node, ast.ImportFrom):
            yield ("." * node.level) + (node.module or "")


def test_runtime_modules_import_only_the_package_and_the_standard_library():
    allowed_third_party = {"pydantic"}
    for path in RUNTIME:
        for name in _imports(path):
            if name.startswith("."):
                assert not name.startswith(".."), f"{path.name} imports outside the package: {name}"
                continue
            top = name.split(".")[0]
            assert top in allowed_third_party or top in sys.stdlib_module_names, f"{path.name}: {name}"


def test_importing_the_library_does_not_load_pandas_or_numpy():
    code = ("import sys, dms_ml.meal_plan.generator, dms_ml.meal_plan.validator, dms_ml.meal_plan.catalogue;"
            "print('pandas' in sys.modules, 'numpy' in sys.modules)")
    out = subprocess.run([sys.executable, "-B", "-c", code], cwd=ROOT, capture_output=True, text=True, check=True)
    assert out.stdout.strip() == "False False"


def test_validator_does_not_use_generator_arithmetic():
    names = set(_imports(PKG / "validator.py"))
    assert not any(n.endswith("arithmetic") or n.endswith("generator") or n.endswith("builder") for n in names)


def test_no_synthetic_ing_identifiers_in_the_library():
    for path in RUNTIME:
        text = path.read_text(encoding="utf-8")
        assert "ING0" not in text and "ING1" not in text, path.name


def test_production_registries_are_declared_empty_in_code():
    text = {p.name: p.read_text(encoding="utf-8") for p in RUNTIME}
    assert "PRODUCTION_POLICIES: dict[str, tuple[str, str]] = {}" in text["policy.py"]
    assert "PRODUCTION_TEMPLATE_REGISTRIES: dict[str, tuple[str, str]] = {}" in text["templates.py"]
    assert "PRODUCTION_CATALOGUES: dict[str, tuple[str, str]] = {}" in text["catalogue.py"]
    assert "APPROVED_METHODS: dict[tuple[str, str], Callable[..., TargetSet]] = {}" in text["targets.py"]
    assert "APPROVED_ADJUSTMENT_RULES: dict[tuple[str, str], object] = {}" in text["glucose.py"]
