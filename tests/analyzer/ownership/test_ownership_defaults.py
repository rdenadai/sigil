"""A default that a call uses counts like the same argument written in it. docs/examples/04-expert/23-linear-types.sl."""

import time

import pytest

from tests.analyzer.ownership.programs import errors

DECLARATIONS = """\
effect Ask:
    fn ask() -> int32:
        ...
fn asks() -> int32 & {Ask}:
    return perform Ask.ask()
protocol Ends:
    @finishes
    fn commit(self, k: int32 = asks()) -> int32 & {Ask}:
        ...
class Tx:
    pub n: int32 = 0
    @finishes
    pub fn commit(self, k: int32 = asks()) -> int32:
        return self.n + k
    @finishes
    pub fn close(self, k: int32 = 1) -> int32:
        return k
    pub fn closing(self, k: int32 = self.close()) -> int32:
        return k
class Sub(Tx):
    pub m: int32 = 0
@finishes(tx)
fn end(tx: Tx, k: int32 = asks()) -> int32:
    return k
@finishes(t)
fn end_any[T](t: T, k: int32 = asks()) -> int32:
    return k
fn ending(tx: Tx, k: int32 = end(tx, 1)) -> int32:
    return k
fn keeping(tx: Tx, held: list[Tx] = [tx]) -> int32:
    return tx.n
fn look(tx: Tx, n: int32 = tx.n) -> int32:
    return n
"""
HOLDS = ("E0394", "`t` is not finished before a call that performs `Ask`")
HELD = ("E0395", "`t` cannot be used after a call that performs `Ask`")

# The declaration, the call that is returned, and the error.
CASES = {
    "method": ("linear let t = Tx()", "t.commit()", HOLDS),
    "written": ("linear let t = Tx()", "t.commit(asks())", HOLDS),
    "affine": ("affine let t = Tx()", "t.commit()", HELD),
    "inherited": ("linear let t = Sub()", "t.commit()", HOLDS),
    "protocol": ("linear let t: Ends = Tx()", "t.commit()", HOLDS),
    "optional": ("linear let t: Option[Tx] = Tx()", "t?.commit() ?? 1", HOLDS),
    "function": ("linear let t = Tx()", "end(t)", HOLDS),
    "generic": ("linear let t = Tx()", "end_any(t)", HOLDS),
    "pipe": ("linear let t = Tx()", "t |> end", HOLDS),
    "ends the object": ("linear let t = Tx()", "t.closing()", ("E0395", "`t` was finished by `close` above")),
    "ends an argument": ("linear let t = Tx()", "ending(t)", ("E0395", "`t` was finished by `end` above")),
    "stores an argument": ("linear let t = Tx()", "keeping(t)", ("E0395", "`t` was stored in another value above")),
    "unused": ("linear let t = Tx()", "t.commit(2)", None),
    "pure": ("linear let t = Tx()", "t.close()", None),
    "a parameter named like a variable": (
        "linear let tx = Tx()\n    linear let t = Tx()",
        "look(t) + tx.close() + t.close()",
        None,
    ),
}


@pytest.mark.parametrize("name", list(CASES))
def test_defaults(name: str) -> None:
    declaration, call, expected = CASES[name]
    source = f"{DECLARATIONS}fn f() -> int32 & {{Ask}}:\n    {declaration}\n    return {call}\n"
    # The place of the error is the call, not the default.
    line = source.count("\n")
    assert [(error.line, error.code, error.message) for error in errors(source)] == (
        [(line, *expected)] if expected else []
    )


def test_defaults_that_use_defaults_are_not_followed_again_and_again() -> None:
    chain = "fn f0(k: int32 = 1) -> int32:\n    return k\n"
    for index in range(1, 25):
        previous = f"f{index - 1}()"
        chain += f"fn f{index}(a: int32 = {previous}, b: int32 = {previous}) -> int32:\n    return a + b\n"
    chain += "fn last(t: Tx, k: int32 = f24()) -> int32:\n    return k\n"
    started = time.monotonic()
    assert not errors(
        f"{DECLARATIONS}{chain}fn f() -> int32:\n    linear let t = Tx()\n    return last(t) + t.close()\n"
    )
    assert time.monotonic() - started < 20
