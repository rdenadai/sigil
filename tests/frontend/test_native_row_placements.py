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
