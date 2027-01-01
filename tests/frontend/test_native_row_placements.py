"""Cross-check row fields and placements from docs/examples/03-advanced/16c-row-types.sl."""

import json
from pathlib import Path

import pytest

from tests.analyzer.test_row_types import HEADER, errors
from tests.frontend.native_check import run_check


@pytest.mark.e2e
@pytest.mark.parametrize(
    "declaration",
    [
        "class Box[R: row]:\n    x: int32 = 0",
        "fn g[R: row](p: { name: string, ...R }) -> None:\n    p.name := 'b'",
        "record Holder:\n    p: { name: string, ... }",
        "class Holder:\n    p: list[{ name: string, ... }] = []",
        "fn g(p: { tags: list[string], ... }) -> None:\n    p.tags.append('z')",
        "fn g[R: row](p: { m: map[string, int32], ...R }) -> None:\n    p.m.clear()",
        """record Pet:
    name: string
fn g(s: Union[Person, Pet]) -> None:
    let r: Option[{ name: string, ... }] = s""",
    ],
)
def test_native_row_rejections(tmp_path: Path, request: pytest.FixtureRequest, declaration: str) -> None:
    source = HEADER + declaration + "\n"
    expected = [(issue.code, issue.message) for issue in errors(source)]
    assert expected
    (tmp_path / "main.sl").write_text(source, encoding="utf-8")
    checked = run_check(request.getfixturevalue("native_codegen"), tmp_path, "--format=json", "main.sl")
    assert checked.returncode == 0, checked.stderr
    assert [(d["code"], d["message"]) for d in json.loads(checked.stdout)["diagnostics"]] == expected


def test_native_generic_row_field_does_not_read_shadowed_module_value(
    native_check_binary: Path, tmp_path: Path
) -> None:
    (tmp_path / "main.sl").write_text(
        """fn read[S: { T: int64 }](x: S) -> int64:
    return x.T
record Rec:
    T: int64
fn compute() -> int64:
    return read(Rec { T: 4 })
const T = comptime compute()
fn main():
    print(T)
"""
    )
    result = run_check(native_check_binary, tmp_path, "--format=json", "main.sl")
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)["diagnostics"] == []
