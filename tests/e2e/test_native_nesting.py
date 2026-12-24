"""Deep and long programs run (docs/examples/02-intermediate/10-pipe-operator.sl)."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_program

pytestmark = [pytest.mark.e2e, E2E_SKIP]

HEADER = """class P:
    pub n: int32
    fn new(n: int32):
        self.n = n
fn f(a: int32) -> int32:
    return a
"""


def test_a_hundred_levels_of_each_construct_run(tmp_path: Path) -> None:
    blocks = [f"{'    ' * (level + 1)}if y == 1:" for level in range(100)]
    lines = [
        "fn main() -> None:",
        "    let y = 1",
        f"    print({'(- P(' * 100}1{').n)' * 100})",
        f"    print({'((y == 1 ? ' * 100}7{' : 2) |> f)' * 100})",
        f"    let nested: {'list[' * 100}int32{']' * 100} = {'[' * 100}1{']' * 100}",
        "    print(nested.len())",
        f"    match {'(' * 100}5{',)' * 100}:",
        f"        {'(' * 100}a{',)' * 100} => print(a)",
        *blocks,
        f"{'    ' * 101}print('inner')",
    ]
    result = run_program(tmp_path, HEADER + "\n".join(lines) + "\n")
    assert (result.returncode, result.stdout) == (0, "1\n7\n1\n5\ninner\n"), result.stderr


def test_a_thousand_terms_and_hundreds_of_branches_run(tmp_path: Path) -> None:
    branches = [line for i in range(2, 300) for line in (f"    else if y == {i}:", "        print(0)")]
    lines = [
        "fn main() -> None:",
        "    let y = 1000",
        f"    print({' + '.join(['y'] * 1000)})",
        f"    print({' and '.join(['y == 1000'] * 1000)})",
        f"    print('a'{'.trim()' * 1000})",
        f"    print(y{' |> f' * 1000})",
        "    if y == 1:",
        "        print(0)",
        *branches,
        "    else:",
        "        print('last')",
    ]
    result = run_program(tmp_path, HEADER + "\n".join(lines) + "\n")
    assert (result.returncode, result.stdout) == (0, "1000000\ntrue\na\n1000\nlast\n"), result.stderr
