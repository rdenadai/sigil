"""The rules of `decreases` in a function, for docs/examples/04-expert/30c-recursion-contracts.sl."""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.analyzer.purity.programs import analyze
from tests.analyzer.test_contracts import found

ALLOWED = {
    "every-kind-of-function": """\
effect Ask:
    fn ask() -> int32:
        ...
fn asks(n: int8) -> int32 & {Ask}:
    decreases n
    return n < 1 ? perform Ask.ask() : asks(n - 1)
async fn waits(n: int64) -> int64:
    decreases n
    return n < 1 ? 0 : await waits(n - 1)
fn size[T](items: list[T], at: int64 = 0) -> int64:
    decreases len(items) - at
    return at < len(items) ? size(items, at=at + 1) : at
""",
    "a-local-function-can-call-the-one-around-it": """\
fn outer(n: int32) -> int32:
    decreases n
    fn inner(k: int32) -> int32:
        return n > 0 ? outer(n - k) : 0
    return inner(1)
""",
    # Its own clause runs outside of the body, where there is no value to compare with.
    "a-clause-that-calls-the-function": """\
pure fn sum(n: int32) -> int32:
    ensures n < 1 or result == n + sum(n - 1)
    decreases n
    return n < 1 ? 0 : n + sum(n - 1)
""",
    # The two are in no recursion together.
    "a-function-with-a-measure-of-its-own": """\
fn down(n: int32) -> int32:
    decreases n
    return n < 1 ? 0 : down(n - 1)
fn twice(n: int32) -> int32:
    decreases n
    return n < 1 ? 0 : down(100) + twice(n - 1)
""",
    # The name after a dot is not the function.
    "a-method-with-the-name-of-the-function": """\
class Tree:
    pub fn total(self, n: int32) -> int32:
        return n + 1
fn get(names: map[int32, int32], key: int32) -> int32:
    decreases key
    return key < 1 ? names.get(key, 0) : get(names, key - 1)
fn total(tree: Tree, n: int32) -> int32:
    decreases n
    return n < 1 ? tree.total(n) : total(tree, n - 1)
fn helper(tree: Tree, n: int32) -> int32:
    return tree.total(n) + total(tree, 1)
""",
    "a-member-of-what-the-function-returns": """\
fn f(n: int32) -> list[int32]:
    decreases n
    return n < 1 ? [1] : f(n - 1).clone()
""",
    # Its helper calls only the method, so it is in no recursion.
    "a-helper-that-calls-such-a-method": """\
class Tree:
    pub fn wrap(self, n: int32) -> int32:
        return n
fn wrap(tree: Tree, n: int32) -> int32:
    decreases n
    return n < 1 ? helper(tree, n) : wrap(tree, n - 1)
fn helper(tree: Tree, n: int32) -> int32:
    return tree.wrap(n)
""",
    "the-word-stays-a-name": """\
fn f() -> int32:
    let decreases = 1
    decreases += 1
    return decreases
""",
}


@pytest.mark.parametrize("source", ALLOWED.values(), ids=ALLOWED)
def test_accepted_recursion_contracts(tmp_path: Path, source: str) -> None:
    analyze(tmp_path, source)


def test_a_function_of_a_module_with_the_same_name_is_no_recursion(tmp_path: Path) -> None:
    source = """\
import mc
fn dn(n: int32) -> int32:
    decreases n
    return n < 1 ? mc.dn(n) : dn(n - 1) + helper(n)
fn helper(n: int32) -> int32:
    return mc.dn(n)
"""
    analyze(tmp_path, source, mc="export fn dn(n: int32) -> int32:\n    return n\n")


CALLS = "    return n < 1 ? 0 : f(n - 1)\n"


@pytest.mark.parametrize(
    ("source", "error"),
    [
        (
            f"fn f(n: int32) -> int32:\n    decreases 1.5\n{CALLS}",
            ("E0300", "`decreases` needs an integer, got float32"),
        ),
        (
            f"fn f(n: int32) -> int32:\n    decreases n > 1\n{CALLS}",
            ("E0300", "`decreases` needs an integer, got bool"),
        ),
        (
            f"fn f(n: int32) -> int32:\n    decreases n\n    decreases -n\n{CALLS}",
            ("E0400", "A function takes one `decreases`"),
        ),
        (
            "fn f(n: int32) -> int32:\n    decreases n\n    return n\n",
            ("E0433", "'f' has a `decreases` and does not call itself"),
        ),
        # The name is a parameter here.
        (
            "fn f(f: Callable[int32, int32]) -> int32:\n    decreases 1\n    return f(1)\n",
            ("E0433", "'f' has a `decreases` and does not call itself"),
        ),
        # So is a call that only a lambda makes: it can run after the function returned.
        (
            "fn f(n: int32) -> int32:\n    decreases n\n    let later = lambda x => f(x)\n    return n\n",
            ("E0433", "'f' has a `decreases` and does not call itself"),
        ),
        (
            "fn f(n: int32) -> int32:\n    decreases n\n    return g(n - 1)\nfn g(n: int32) -> int32:\n"
            "    return h(n)\nfn h(n: int32) -> int32:\n    decreases n\n    return n < 1 ? 0 : f(n)\n",
            ("E0432", "'g' needs a `decreases` too"),
        ),
        (
            f"fn main() -> None:\n    fn f(n: int32) -> int32:\n        decreases n\n    {CALLS}    print(f(1))\n",
            ("E0400", "A local function takes no `decreases`"),
        ),
        (
            "class C:\n    fn f(self, n: int32) -> int32:\n        decreases n\n"
            "        return n < 1 ? 0 : self.f(n - 1)\n",
            ("E0400", "A method takes no `decreases`"),
        ),
        (
            "fn same(g: Callable[int32, int32]) -> Callable[int32, int32]:\n    return g\n"
            f"@same\nfn f(n: int32) -> int32:\n    decreases n\n{CALLS}",
            ("E0400", "A decorated function takes no `decreases`"),
        ),
        (
            "fn noisy(n: int32) -> int32:\n    print(n)\n    return n\n"
            f"fn f(n: int32) -> int32:\n    decreases noisy(n)\n{CALLS}",
            ("E0390", "The `decreases` clause of 'f' must be pure but calls 'noisy', which prints"),
        ),
    ],
)
def test_rejected_recursion_contracts(tmp_path: Path, source: str, error: tuple[str, str]) -> None:
    assert [(code, message) for code, _, message in found(tmp_path, source)] == [error]
