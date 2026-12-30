"""Diagnostics that the reference gives and an audit of harvested programs found missing."""

import json
from pathlib import Path

import pytest

from src.cli.command import main
from tests.frontend.native_check import run_check


@pytest.mark.parametrize(
    "source",
    [
        pytest.param("print(headers.get('content-type', ''))\n", id="method-of-unknown-name"),
        pytest.param("let port = nope.field\n", id="field-of-unknown-name"),
        pytest.param("counter := counter + 1\n", id="value-before-unknown-target"),
        pytest.param("let pair = (first, second)\n", id="every-tuple-element"),
        pytest.param("let items = [first, second]\n", id="every-list-element"),
        pytest.param("super(left=1)\n", id="super-outside-class"),
        pytest.param("let x: byte\n", id="byte-without-value"),
        pytest.param("let x: None\n", id="none-without-value"),
        pytest.param("let x: complex\n", id="complex-without-value"),
        pytest.param("fn discard(_: int32):\n    let _ = 42\n", id="discard-over-parameter"),
        pytest.param("let x = ...\n", id="ellipsis-value"),
        pytest.param("const x: Ellipsis = ...\n", id="ellipsis-annotation"),
        pytest.param("let found = wanted in values ? 'with' : 'without'\n", id="needle-and-ternary"),
        pytest.param("let x = a |> b\n", id="stage-after-failed-value"),
        pytest.param("@log\nfn f() -> None:\n    print(1)\n", id="unknown-decorator"),
        pytest.param("by_title.get('buy', paint).finish()\n", id="top-level-method-call"),
        pytest.param("self.lines = lines\n", id="value-before-unknown-member"),
        pytest.param("shop.cart := 1\n", id="member-of-unknown-target"),
        pytest.param("x++\n", id="increment-of-unknown-name"),
        pytest.param("names := []\n", id="empty-value-of-unknown-target"),
        pytest.param("next.add(1)\n", id="member-of-builtin-function"),
        pytest.param("fn main():\n    print(...)\n", id="print-ellipsis"),
        pytest.param("fn main():\n    let v = m![a, b]\n", id="every-matrix-element"),
        pytest.param("unsafe:\n    print(1)\n", id="top-level-unsafe"),
    ],
)
def test_check_matches_reference(
    source: str, native_check_binary: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch
) -> None:
    (tmp_path / "main.sl").write_text(source)
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("SIGIL_NATIVE_FRONTEND", raising=False)
    status = main(["check", "main.sl", "--format=json"])
    expected = json.loads(capsys.readouterr().out)

    result = run_check(native_check_binary, tmp_path, "main.sl", "--format=json")

    assert (result.returncode, json.loads(result.stdout)) == (status, expected), result.stderr
