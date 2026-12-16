"""A clause forwards each outer operation with the types of that operation."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan


pytestmark = [pytest.mark.e2e, E2E_SKIP]

PROGRAM = """effect Inner:
    fn pick(value: int32) -> int32:
        ...

effect Outer:
    fn ask(size: int64) -> int32:
        ...
    fn tag(text: string) -> string:
        ...

class Client:
    fn ask(self, size: int64) -> int32 & {Outer}:
        let answer: int32 = perform Outer.ask(size)
        return answer

fn ask(size: int64) -> int32 & {Outer}:
    let answer: int32 = perform Outer.ask(size)
    return answer

fn choose() -> int32 & {Inner}:
    let first: int32 = perform Inner.pick(3)
    let second: int32 = perform Inner.pick(4)
    return first + second

fn route(size: int64, text: string, client: Option[Client]) -> int32 & {Outer}:
    return handle choose():
        effect Inner.pick(value):
            CLAUSE

fn main() -> None:
    let size: int64 = 5000000000
    let text: string = input()
    let client: Option[Client] = Client()
    let result: int32 = handle route(size, text, client):
        effect Outer.ask(size):
            print(size)
            return resume 1
        effect Outer.tag(text) => resume `<{text}>`
    print(result)
"""


@pytest.mark.parametrize(
    ("clause", "expected"),
    [
        pytest.param(
            """let answer: int32 = ask(size)
            return resume value""",
            "5000000000\n5000000000\n7\n",
            id="call",
        ),
        pytest.param(
            """let answer: Option[int32] = client?.ask(size)
            return resume value""",
            "5000000000\n5000000000\n7\n",
            id="safe_call",
        ),
        pytest.param(
            """try:
                let answer: int32 = perform Outer.ask(size)
                return resume value
            finally:
                print('done')""",
            "5000000000\n5000000000\n" + "done\n" * 5 + "7\n",
            id="try_body",
        ),
        pytest.param(
            """let answer: string = perform Outer.tag(text)
            print(answer)
            return resume value""",
            "<abc>\n<abc>\n7\n",
            id="string",
        ),
    ],
)
def test_outward_operation_keeps_its_argument_type(tmp_path: Path, clause: str, expected: str) -> None:
    # docs/examples/04-expert/20-effects.sl: the inner operation takes int32, the outer ones do not.
    run_with_asan(tmp_path, PROGRAM.replace("CLAUSE", clause), expected, input_data="abc\n")
