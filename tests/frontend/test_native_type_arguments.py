"""Named type arguments bind associated protocol types only. See docs/examples/03-advanced/16b-generic-protocol-specializations.sl."""

import json
from pathlib import Path

import pytest

from tests.analyzer.test_named_type_arguments import DECLARATIONS
from tests.frontend.native_check import run_check


@pytest.mark.parametrize(
    ("expression", "argument"),
    [
        ("Box[T=int32](1)", "T=int32"),
        ("Box[T=int32].make(1)", "T=int32"),
        ("Box(1).first[U=string]('a')", "U=string"),
        ("two[int32, B=string](1, 'a')", "B=string"),
        ("two[B=string, A=list[int32]](1, 'a')", "B=string"),
        ("two[int32, B=string]", "B=string"),
        ("Pair[A=int32, B=string]{a: 1, b: 'x'}", "A=int32"),
        ("Tree[T=int32].Leaf { value: 1 }", "T=int32"),
        ("Tree[T=int32].Empty", "T=int32"),
    ],
)
def test_named_type_argument(native_check_binary: Path, tmp_path: Path, expression: str, argument: str) -> None:
    source = DECLARATIONS + expression + "\n"
    (tmp_path / "main.sl").write_text(source, encoding="utf-8")
    result = run_check(native_check_binary, tmp_path, "--format=json", "main.sl")
    assert result.returncode == 0, result.stderr
    (issue,) = json.loads(result.stdout)["diagnostics"]
    line = source.splitlines()[-1]
    assert (issue["code"], issue["column"]) == ("E0372", line.index(argument) + 1)
    assert (
        issue["message"]
        == f"Type argument '{argument}' has a name, but only the associated types of a protocol have names"
    )
    assert issue["help"] == f"Write '{argument.partition('=')[2]}'"
