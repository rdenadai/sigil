"""The SMT-LIB 2 text of a function, and what verification refuses to translate.

Coverage program: docs/examples/04-expert/32-static-verification.sl
"""

from __future__ import annotations

from pathlib import Path

import pytest

from src.analyzer.types import BYTE, INT8, INT32, INT64
from src.verification.conditions import Conditions, conditions
from src.verification.program import NotModelled, Program
from src.verification.script import Script, Value, constant
from tests.verification.programs import analyze


def _conditions(tmp_path: Path, source: str, name: str) -> Conditions:
    program = Program(*analyze(tmp_path, source))
    module, subject = next(item for item in program.subjects() if item[1].name == name)
    return conditions(program, module, subject)


def test_a_function_becomes_definitions_facts_and_obligations(tmp_path: Path) -> None:
    source = """pure fn next(x: int32) -> int32:
    requires x < 10
    ensures result > x
    return x + 1
"""
    found = _conditions(tmp_path, source, "next")
    assert found.script.lines == [
        "(declare-fun v1 () (_ BitVec 32))",
        "(define-fun t2 () Bool (bvslt v1 (_ bv10 32)))",
        "(assert t2)",
        "(define-fun t3 () (_ BitVec 32) (bvadd v1 (_ bv1 32)))",
        "(define-fun t4 () Bool (= ((_ sign_extend 1) t3)"
        " (bvadd ((_ sign_extend 1) v1) ((_ sign_extend 1) (_ bv1 32)))))",
        "(assert t4)",
        "(define-fun t5 () Bool (bvsgt t3 v1))",
        "(assert t5)",
    ]
    limits = "(- 2147483648) {0}) (<= {0} 2147483647))"
    assert found.script.whole_lines == [
        f"(declare-fun v1 () Int) (assert (and (<= {limits.format('v1')})",
        "(define-fun t2 () Bool (< v1 10))",
        "(assert t2)",
        "(define-fun t3 () Int (+ v1 1))",
        f"(define-fun t4 () Bool (and (<= {limits.format('t3')})",
        "(assert t4)",
        "(define-fun t5 () Bool (> t3 v1))",
        "(assert t5)",
    ]
    assert [(item.text, item.goal, item.facts, item.path) for item in found.obligations] == [
        ("the assumptions of 'next'", "true", 3, "true"),
        ("this sum fits int32", "t4", 5, "true"),
        ("`ensures result > x`", "t5", 7, "true"),
    ]


def test_an_obligation_in_a_branch_has_the_path_to_it(tmp_path: Path) -> None:
    source = """pure fn share(x: int32, y: int32) -> int32:
    if y != 0:
        return x % y
    return 0
"""
    found = _conditions(tmp_path, source, "share")
    (obligation,) = found.obligations
    assert (obligation.text, obligation.path) == ("this divisor is not 0", "t3")
    assert found.script.lines[2] == "(define-fun t3 () Bool (distinct v2 (_ bv0 32)))"


def test_arithmetic_that_always_fits_makes_no_obligation() -> None:
    script = Script()
    small = script.declare(INT32)
    wide = script.widen(small, INT64)
    product, check = script.arithmetic("*", wide, wide)
    assert check.goal == "true"
    # 2 ** 62 is the largest square, so three of them do not fit.
    double, check = script.arithmetic("+", product, script.widen(small, INT64))
    assert check.goal == "true"
    assert script.arithmetic("*", double, constant(3, INT64))[1].goal != "true"
    lowest = script.widen(constant(-128, INT8), INT32)
    assert script.arithmetic("*", lowest, constant(-16777216, INT32))[1].goal != "true"
    assert script.arithmetic("*", lowest, constant(16777216, INT32))[1].goal == "true"
    unsigned = script.widen(Value(BYTE, "(_ bv200 8)"), INT32)
    assert script.arithmetic("-", unsigned, constant(-(2**31) + 200, INT32))[1].goal != "true"


@pytest.mark.parametrize(
    ("body", "reason"),
    [
        (
            "    for i in range(0, x):\n        assert i >= 0\n    return x",
            "a loop over something other than a range like `0..n`",
        ),
        ("    let s = 0\n    loop s < x:\n        s++\n    return s", "the operator `++` here"),
        ("    return x ** 2", "the operator `**`"),
        ("    let s = `{x}`\n    return x", "a value of type string"),
        ("    return match (x, 1):\n        (1, y) => y\n        _ => 0", "code that has no exact translation"),
        ("    return f(x)", "it calls itself"),
        ("    let (a, b) = (x, x)\n    return a", "destructuring"),
        ("    return other(value=x)", "a call with a named or a spread argument"),
        ("    return x |> other", "a pipe"),
        ("    let s = x\n    s++\n    return s", "the operator `++` here"),
        ("    return int32(float64(x))", "a value of type float64"),
        ("    return x + changing", "the variable 'changing' of the module"),
    ],
)
def test_what_has_no_exact_translation_is_refused(tmp_path: Path, body: str, reason: str) -> None:
    source = f"""let changing = 1
pure fn other(value: int32) -> int32:
    return value
fn f(x: int32) -> int32:
    requires x > 0
{body}
"""
    with pytest.raises(NotModelled) as refused:
        _conditions(tmp_path, source, "f")
    assert refused.value.reason == reason


def test_a_condition_that_may_not_end_is_refused(tmp_path: Path) -> None:
    source = """pure fn spin(x: int32) -> int32:
    requires x > 0
    ensures result > 0
    return spin(x)

pure fn user(x: int32) -> int32:
    requires spin(x) > 0
    return x
"""
    with pytest.raises(NotModelled, match="'spin' in a condition, which may not end"):
        _conditions(tmp_path, source, "user")


def test_calls_that_repeat_their_work_stop_at_a_limit(tmp_path: Path) -> None:
    steps = "".join(
        f"pure fn f{index + 1}(x: int32) -> int32:\n    return f{index}(x) ^ f{index}(x + 1)\n" for index in range(20)
    )
    source = f"pure fn f0(x: int32) -> int32:\n    return x\n{steps}"
    with pytest.raises(NotModelled, match="so much code"):
        _conditions(tmp_path, source, "f20")
