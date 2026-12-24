"""A pure function can finish a value that it created, and no other. See docs/examples/04-expert/23-linear-types.sl."""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.analyzer.purity.programs import errors

TYPES = """\
class Tx:
    pub log: list[string] = []
    pub fn add(self, s: string) -> None:
        self.log.append(s)
    @finishes
    pub fn commit(self) -> int64:
        return self.log.len()
class Sub2(Tx):
    pub override fn commit(self) -> int64:
        return 0
protocol Ends:
    @finishes
    fn commit(self) -> int64
@finishes(tx)
fn done(tx: Tx) -> int64:
    return 1
"""

BAD = {
    "finish-parameter": """\
pure fn f(tx: Tx) -> int64:
    return tx.commit()
""",
    "finish-parameter-function": """\
pure fn f(tx: Tx) -> int64:
    return done(tx)
""",
    "finish-parameter-sub": """\
pure fn f(tx: Sub2) -> int64:
    return tx.commit()
""",
    "finish-part": """\
class H:
    pub tx: Tx = Tx()
pure fn f(h: H) -> int64:
    return h.tx.commit()
""",
    "finish-declared": """\
@finishes(tx)
pure fn f(tx: Tx) -> int64:
    return 1
""",
    "finish-method-declared": """\
class A:
    pub v: int32 = 0
    @finishes
    pub pure fn end(self) -> int64:
        return 1
""",
    "finish-protocol": """\
pure fn f[E: Ends](e: E) -> int64:
    return e.commit()
fn u() -> int64:
    return f(Tx())
""",
    "finish-alias": """\
pure fn f(tx: Tx) -> int64:
    let t = tx
    return t.commit()
""",
    "finish-linear-of-parameter": """\
pure fn f(tx: Tx) -> int64:
    linear let t = tx
    return t.commit()
""",
    "finish-record": """\
record Token:
    id: int32
@finishes(t)
fn burn(t: Token) -> int32:
    return t.id
pure fn f(t: Token) -> int32:
    return burn(t)
""",
    "finish-record-helper": """\
record Token:
    id: int32
@finishes(t)
fn burn(t: Token) -> int32:
    return t.id
fn g(t: Token) -> int32:
    return burn(t)
pure fn f(t: Token) -> int32:
    return g(t)
""",
}

GOOD = {
    "finish-own": """\
pure fn f() -> int64:
    linear let tx = Tx()
    tx.add('a')
    return tx.commit()
""",
    "finish-own-function": """\
pure fn f() -> int64:
    linear let tx = Tx()
    tx.add('a')
    return done(tx)
""",
    "finish-return": """\
pure fn f() -> Tx:
    linear let tx = Tx()
    tx.add('a')
    return tx
""",
}


@pytest.mark.parametrize("program", BAD.values(), ids=BAD)
def test_finishing_with_an_effect_is_not_pure(tmp_path: Path, program: str) -> None:
    found = errors(tmp_path, TYPES + program)

    assert found
    assert {code for code, *_ in found} <= {"E0390", "E0391", "E0392", "E0393"}


@pytest.mark.parametrize("program", GOOD.values(), ids=GOOD)
def test_finishing_without_an_effect_is_pure(tmp_path: Path, program: str) -> None:
    assert errors(tmp_path, TYPES + program) == []
