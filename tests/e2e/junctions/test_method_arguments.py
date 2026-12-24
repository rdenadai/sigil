"""The arguments of a method call on a junction, which is analyzed once for each member."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan


pytestmark = [pytest.mark.e2e, E2E_SKIP]


# docs/examples/03-advanced/18-junctions.sl: a method call runs for each member with the same arguments.
def test_a_method_call_takes_a_match_and_a_call_with_named_arguments(tmp_path: Path) -> None:
    source = """class Tag:
    pub text: string
    fn new(text: string):
        self.text = text
    fn around(self, value: string) -> string:
        return `{self.text}{value}`
fn join(a: string, b: string = 'b') -> string:
    return `({a}{b})`
fn main() -> None:
    let tags: any[Tag] = any(Tag('x'), Tag('y'))
    print(tags.around(join('a', b='c')))
    print(tags.around(match 1:
        n if n > 3 => join('a')
        _ => '1'))
    print(tags[0].around(any(join(b='d', a='e'), 'f')))
"""
    run_with_asan(tmp_path, source, "any('x(ac)', 'y(ac)')\nany('x1', 'y1')\nany('x(ed)', 'xf')\n")
