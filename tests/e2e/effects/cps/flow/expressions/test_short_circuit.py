"""Short circuit operands that suspend."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan


pytestmark = [pytest.mark.e2e, E2E_SKIP]


@pytest.mark.parametrize(
    ("expression", "argument", "expected"),
    [
        ("true and perform Choice.check(flag)", "false", "false"),
        ("false or perform Choice.check(flag)", "true", "true"),
    ],
)
def test_short_circuit_declaration_reads_shadowed_binding(
    tmp_path: Path, expression: str, argument: str, expected: str
) -> None:
    # docs/examples/04-expert/20-effects.sl: an initializer runs before its name is bound.
    run_with_asan(
        tmp_path,
        f"""effect Choice:
    fn check(value: bool) -> bool:
        ...

fn choose(flag: bool) -> bool & {{Choice}}:
    if 1 == 1:
        let flag = {expression}
        return flag
    return false

fn main() -> None:
    let result: bool = handle choose({argument}):
        effect Choice.check(value) => resume value
    print(result)
""",
        f"{expected}\n",
    )


CONDITIONS = """effect Choice:
    fn flag() -> bool:
        ...
    fn pick() -> int32:
        ...

fn choose() -> string & {Choice}:
BODY

fn main() -> None:
    let result: string = handle choose():
        effect Choice.flag():
            let first: string = resume true
            let second: string = resume false
            return `{first}|{second}`
        effect Choice.pick() => resume 3
    print(result)
"""


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        pytest.param(
            "if perform Choice.flag() and perform Choice.pick() > 1:\n    return `y`\nreturn `n`",
            "y|n\n",
            id="if-and",
        ),
        pytest.param(
            "let picked: int32 = 0\nif perform Choice.flag() or (perform Choice.pick() + picked) > 5:\n"
            "    return `y`\nreturn `n`",
            "y|n\n",
            id="if-or",
        ),
        pytest.param(
            "let ok: bool = perform Choice.pick() > 2 and perform Choice.flag()\nreturn `{ok}`",
            "true|false\n",
            id="declaration",
        ),
        pytest.param(
            "if not (perform Choice.flag() and perform Choice.pick() > 1):\n    return `n`\nreturn `y`",
            "y|n\n",
            id="negated",
        ),
        pytest.param(
            "let count: int32 = 0\nloop count < 3 and perform Choice.flag():\n    count := count + 1\nreturn `{count}`",
            "3|2|1|0\n",
            id="loop-condition",
        ),
    ],
)
def test_logical_operands_perform(tmp_path: Path, body: str, expected: str) -> None:
    # docs/examples/04-expert/20-effects.sl: the right operand performs only when the left one does not decide.
    run_with_asan(
        tmp_path, CONDITIONS.replace("BODY", "\n".join(f"    {line}" for line in body.splitlines())), expected
    )
