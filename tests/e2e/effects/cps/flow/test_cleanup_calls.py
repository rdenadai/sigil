"""`finally` that calls methods of class values in functions with effects."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan


pytestmark = [pytest.mark.e2e, E2E_SKIP]

# docs/examples/04-expert/20-effects.sl: a frame runs its cleanup once per clone and once for the original.
SOURCE = """effect Ask:
    fn next() -> int32:
        ...

class File:
    name: string
    fn new(name: string) -> File:
        self.name = name
        return self
    fn close(self) -> string:
        print(`close {self.name}`)
        return `closed {self.name}`
    fn sync(self) -> Result[string, string]:
        return Err(`sync {self.name}`)

fn work(tag: string) -> Result[int32, string] & {Ask}:
    let file: File = File(tag)
    let held: Option[File] = file
    try:
        let first: int32 = perform Ask.next()
        return Ok(first + perform Ask.next())
    finally:
        BODY

fn main() -> None:
    let tag: string = input()
    let resumed: Result[int32, string] = handle work(tag):
        effect Ask.next() => resume 4
    print(resumed == Ok(8))
    let aborted: Result[int32, string] = handle work(tag):
        effect Ask.next() => abort Ok(9)
    print(aborted == Ok(9))
    let last: Result[int32, string] = handle work(tag):
        effect Ask.next():
            resume 1
            return resume 2
    print(last == Ok(4))
"""


@pytest.mark.parametrize(
    ("body", "line"),
    [
        ("file.close()", "close a\n"),
        ("held?.close()", "close a\n"),
        ("File(`new {tag}`).close()", "close new a\n"),
        ("let (count, text) = (1, file.close())\n        print(text)", "close a\nclosed a\n"),
        ("`{file.close()}!`", "close a\n"),
        ("try:\n            print(try file.sync())\n        catch error:\n            print(error)", "sync a\n"),
    ],
)
def test_finally_releases_what_a_method_call_owns(tmp_path: Path, body: str, line: str) -> None:
    run_with_asan(
        tmp_path,
        SOURCE.replace("BODY", body),
        f"{line * 3}true\n{line}true\n{line * 7}true\n",
        input_data="a\n",
    )
