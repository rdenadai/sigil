"""Handled calls that return None and take a performed argument.

Coverage programs: docs/examples/04-expert/20-effects.sl and docs/examples/03-advanced/12-modules-and-imports.sl.
"""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan


pytestmark = [pytest.mark.e2e, E2E_SKIP]

MODULE = """module store
export fn put(xs: list[string], value: string) -> None:
    xs.append(value)
    return None
"""


@pytest.mark.parametrize(
    ("computation", "expected"),
    [
        ("put(xs, perform Name.get())", "[a, x]\n[]\n"),
        ("store.put(xs, perform Name.get())", "[a, x]\n[]\n"),
        ("s.put(xs, perform Name.get())", "[a, x]\n[]\n"),
        ("xs.append(perform Name.get())", "[a, x]\n[]\n"),
        ("xs.insert(0, perform Name.get())", "[x, a]\n[]\n"),
        ("bag.add(perform Name.get())", "[a]\n[x]\n"),
        ("bag.add(wrap(perform Name.get()))", "[a]\n[-x-]\n"),
    ],
)
def test_handle_runs_none_call_with_performed_argument(tmp_path: Path, computation: str, expected: str) -> None:
    (tmp_path / "store.sl").write_text(MODULE, encoding="utf-8")
    run_with_asan(
        tmp_path,
        f"""import store
import store as s

effect Name:
    fn get() -> string:
        ...

fn put(xs: list[string], value: string) -> None:
    xs.append(value)
    return None

fn wrap(value: string) -> string:
    return `-{{value}}-`

class Bag:
    pub items: list[string] = []

    pub fn add(self, value: string) -> None:
        self.items.append(value)
        return None

fn main() -> None:
    let xs: list[string] = ['a']
    let bag = Bag()
    handle {computation}:
        effect Name.get() => resume 'x'
    print(xs)
    print(bag.items)
""",
        expected,
    )


def test_handle_runs_none_call_whose_clause_aborts(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Name:
    fn get() -> string:
        ...

fn main() -> None:
    let xs: list[string] = ['a']
    handle xs.append(perform Name.get()):
        effect Name.get():
            print('aborted')
            return None
    print(xs)
""",
        "aborted\n[a]\n",
    )
