"""Compare construction safety against the reference class analyzer."""

import json
from pathlib import Path

import pytest

from tests.analyzer.test_unset_fields import ACCEPTED, BASE, DERIVED, REJECTED, errors
from tests.frontend.native_check import run_check


@pytest.mark.e2e
@pytest.mark.parametrize(
    "source",
    [
        *(pytest.param(source, id=f"safe-{name}") for name, source in ACCEPTED.items()),
        *(pytest.param(source, id=f"unsafe-{name}") for name, source in REJECTED.items()),
        DERIVED.format(value="self.name"),
        DERIVED.format(value="self.kind"),
    ],
)
def test_native_constructor_access(request: pytest.FixtureRequest, tmp_path: Path, source: str) -> None:
    modules = {"base": BASE} if source.startswith("from base") else {}
    reference = errors(tmp_path, source, **modules)
    native_codegen = request.getfixturevalue("native_codegen")
    checked = run_check(native_codegen, tmp_path, "--format=json", "main.sl")
    assert checked.returncode in (0, 1), checked.stderr
    found = json.loads(checked.stdout)["diagnostics"]
    keys = ("code", "message", "line", "column", "note", "help")
    assert [tuple(item[key] for key in keys) for item in found] == [
        tuple(getattr(issue, key) for key in keys) for issue in reference
    ]
