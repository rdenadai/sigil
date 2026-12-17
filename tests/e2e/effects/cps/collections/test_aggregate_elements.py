"""Effectful loops over lists of records and tuples."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan


pytestmark = [pytest.mark.e2e, E2E_SKIP]

PROGRAM = """record Item:
    name: string
    weight: int32

effect Choice:
    fn pick() -> int32:
        ...

fn choose(items: list[Item], pairs: list[tuple[string, int32]]) -> string & {Choice}:
BODY

fn main() -> None:
    let items: list[Item] = [Item { name: `a`, weight: 1 }, Item { name: `b`, weight: 2 }]
    let pairs: list[tuple[string, int32]] = [(`x`, 3), (`y`, 4)]
    let result: string = handle choose(items, pairs):
        effect Choice.pick():
            let first: string = resume 1
            let second: string = resume 2
            return `{first}|{second}`
    print(result)
"""


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        pytest.param(
            """let text: string = ``
for item in items:
    text := `{text}{item.name}{item.weight * perform Choice.pick()}`
return text""",
            "a1b2|a1b4|a2b2|a2b4\n",
            id="records",
        ),
        pytest.param(
            """let text: string = ``
for pair in pairs:
    let (name, weight) = pair
    let factor: int32 = perform Choice.pick()
    text := `{text}{name}{weight * factor}`
return text""",
            "x3y4|x3y8|x6y4|x6y8\n",
            id="tuples",
        ),
    ],
)
def test_loop_over_aggregate_elements_performs(tmp_path: Path, body: str, expected: str) -> None:
    # docs/examples/04-expert/20-effects.sl: each resumed branch keeps the element it was iterating.
    run_with_asan(tmp_path, PROGRAM.replace("BODY", "\n".join(f"    {line}" for line in body.splitlines())), expected)
