"""Record union fields across effects for docs/examples/04-expert/20-effects.sl."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan

pytestmark = [pytest.mark.e2e, E2E_SKIP]


@pytest.mark.parametrize("member", ["42", "text"])
@pytest.mark.parametrize(
    ("handler", "expected"),
    [
        ("let a = resume item\n            let b = resume item\n            return a + b", "2\n"),
        ("abort 7", "7\n"),
    ],
)
def test_record_union_field_effect_result(tmp_path: Path, member: str, handler: str, expected: str) -> None:
    run_with_asan(
        tmp_path,
        """record Box:
    value: union[int32, string]
effect Choice:
    fn pick(value: Box) -> Box:
        ...
fn consume(box: Box) -> int32:
    return 1
fn choose(box: Box) -> int32 & {Choice}:
    let result: Box = perform Choice.pick(box)
    return consume(result)
fn main() -> None:
    let text: string = input()
    let value: union[int32, string] = MEMBER
    let box: Box = Box { value: value }
    let result: int32 = handle choose(box):
        effect Choice.pick(item):
            HANDLER
    print(result)
""".replace("MEMBER", member).replace("HANDLER", handler),
        expected,
        input_data="hello\n",
    )
