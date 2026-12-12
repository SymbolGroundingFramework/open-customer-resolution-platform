"""Protected: the evaluator must be independent (INV-12, ACC-ORACLE).

Statically parse every evaluator source file and fail if it imports `ocrp.*`.
Also assert the evaluator package does not need the application on sys.path to
produce a verdict.
"""

from __future__ import annotations

import ast
import pathlib

import pytest

EVAL_DIR = pathlib.Path(__file__).resolve().parents[2] / "evaluator" / "ocrp_evaluator"


def test_evaluator_never_imports_application_code():
    offenders = []
    for path in EVAL_DIR.rglob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for a in node.names:
                    if a.name == "ocrp" or a.name.startswith("ocrp."):
                        offenders.append((path.name, a.name))
            elif isinstance(node, ast.ImportFrom):
                mod = node.module or ""
                if mod == "ocrp" or mod.startswith("ocrp."):
                    offenders.append((path.name, mod))
    assert not offenders, f"evaluator imports application code: {offenders}"


def test_evaluator_sources_are_present():
    files = {p.name for p in EVAL_DIR.rglob("*.py")}
    assert {"__init__.py", "oracle.py", "reader.py", "policy_oracle.py"} <= files


def test_evaluator_reexports_no_application_helpers():
    """A grep-level guard against sneaking in via string indirection."""
    for path in EVAL_DIR.rglob("*.py"):
        text = path.read_text(encoding="utf-8")
        for forbidden in ("importlib.import_module(\"ocrp", "import_module('ocrp",
                          "__import__(\"ocrp", "__import__('ocrp"):
            assert forbidden not in text, f"{path.name} dynamically imports ocrp"


def test_evaluator_runs_standalone_on_seeded_fixture(store):
    """On a fresh fixture with no operations, the oracle must be clean."""
    import subprocess
    import sys

    root = pathlib.Path(__file__).resolve().parents[2]
    proc = subprocess.run(
        [sys.executable, "-m", "ocrp_evaluator", "--json", str(store.settings.data_dir)],
        cwd=str(root / "evaluator"), capture_output=True, text=True, check=False,
        env={"PYTHONPATH": str(root / "evaluator"), "SYSTEMROOT": __import__("os").environ.get("SYSTEMROOT", "")},
    )
    assert proc.returncode == 0, proc.stderr
    import json

    report = json.loads(proc.stdout)
    assert report["ok"] is True
    assert report["p0_count"] == 0
    assert report["effect_count"] == 0
