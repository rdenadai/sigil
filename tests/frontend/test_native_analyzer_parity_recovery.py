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
        pytest.param("clone(items)\n", id="clone-unknown"),
        pytest.param("print(hash(coin))\n", id="hash-unknown"),
        pytest.param("let x = make[string]\n", id="unknown-specialization"),
        pytest.param("fn main():\n    let r = any(1, 2).nothing()\n", id="junction-without-member"),
        pytest.param("fn main():\n    return match c:\n        _ => 3\n", id="match-unknown-subject"),
        pytest.param("assert_matches(parse(1), Ok(7))\n", id="pattern-unknown-subject"),
        pytest.param("@verify()\nfn half(x: int32) -> int32:\n    return x\n", id="unknown-decorator-call"),
        pytest.param("@log\n@trace\nfn f():\n    print(1)\n", id="two-unknown-decorators"),
        pytest.param("let x: Worker[Found] = 1\n", id="inner-type-first"),
        pytest.param("fn f():\n    loop i < 3:\n        invariant i > 0\n        i += 1\n", id="condition-before-invariant"),
        pytest.param("print(Version(1) <= Version(2) < Version(3))\n", id="every-chained-operand"),
        pytest.param("print(names == [])\n", id="empty-after-unknown"),
        pytest.param("let a = shapes.Shape.Circle { radius: 1 }\n", id="unknown-qualified-record"),
        pytest.param("fn main():\n    let x\n", id="declaration-without-value"),
        pytest.param("let value = try t ? 1 : 0\n", id="try-unknown"),
        pytest.param("rules := [Rule.Port { number: 1 }]\n", id="target-after-collection"),
        pytest.param("let v = match c:\n    1 => match d:\n        _ => 3\n    _ => 4\n", id="nested-unknown-match"),
        pytest.param("fn main():\n    let c: complex = 1i\n    print(c.real)\n", id="complex-field"),
        pytest.param("let value = try t + 1\n", id="try-over-failed-sum"),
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
