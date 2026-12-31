"""An interpolation writes its integers without a text for each; the result and the order of evaluation stay.

Coverage program: docs/examples/01-basics/05-strings-and-interpolation.sl
"""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan

pytestmark = [pytest.mark.e2e, E2E_SKIP]

SOURCE = """\
effect Ask:
    fn ask(number: int32) -> string:
        ...

class Counter:
    pub value: int = 0

    fn next(self) -> int:
        self.value := self.value + 1
        return self.value

fn walk(start: int) -> string & {Ask}:
    let text = ''
    for i in range(3):
        let answer = `{start}:{perform Ask.ask(i)}:{i}`
        text := `{text}[{answer}]`
    return text

fn numbers(limit: int32) -> Iterator[string]:
    for i in range(limit):
        yield `{i}-{i + 1}`

fn show() -> Result[None, PipelineError]:
    for text in numbers(2):
        print(text)
    return Ok(None)

fn main() -> None:
    let low: int64 = -9223372036854775807 - 1
    let high: int64 = 9223372036854775807
    let small: int8 = -128
    let octet: byte = byte(255)
    let zero: int32 = 0
    print(`{low} {high} {small} {octet} {zero}`)
    print(`{zero}`)
    let counter = Counter()
    print(`{counter.next()},{counter.next()},{counter.value}`)
    let kept = `{high}`
    for i in range(3):
        kept := `{kept}{i}`
    print(kept)
    let _ = show()
    let walked: string = handle walk(7):
        effect Ask.ask(number) => resume `<{number}>`
    print(walked)
"""

EXPECTED = """\
-9223372036854775808 9223372036854775807 -128 255 0
0
1,2,2
9223372036854775807012
0-1
1-2
[7:<0>:0][7:<1>:1][7:<2>:2]
"""


@pytest.mark.parametrize("optimize", [False, True])
def test_interpolated_integers_keep_their_text_and_order(tmp_path: Path, optimize: bool) -> None:
    run_with_asan(tmp_path, SOURCE, EXPECTED, optimize=optimize)
