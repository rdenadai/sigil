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
