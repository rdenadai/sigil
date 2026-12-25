"""A type test in a `try`, a `catch` or a `finally` narrows only in that block.

Coverage: docs/examples/03-advanced/15f-union-patterns.sl
"""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan


pytestmark = [pytest.mark.e2e, E2E_SKIP]


def words(text: str) -> str:
    """The programs print one word, or one value, on a line."""
    return "\n".join(text.split()) + "\n"


def test_a_value_has_its_declared_type_after_each_block(tmp_path: Path) -> None:
    source = """fn risky(n: int64) -> Result[int64, string]:
    if n == 3:
        return Err('bad')
    return Ok(n)

fn fin(v: Union[int64, string]) -> string:
    try:
        if v is string:
            return `text-{v}`
        print(v + 1)
    finally:
        if v is int64:
            print(v + 2)
        else:
            print(`fin-{v}`)
        print(v == 1)
    print(v == 1)
    if v is int64:
        return `{v + 3}`
    return v

fn caught(v: Union[int64, string]) -> Result[None, string]:
    try:
        if v is string:
            return Ok(None)
        print(try risky(v))
    catch e:
        print(v == 3)
        if v is string:
            return Ok(None)
        print(e)
        print(v + 1)
    print(v == 3)
    match v:
        n: int64 => print(n)
        s: string => print(s)
    return Ok(None)

fn before(v: Union[int64, string]) -> Result[None, string]:
    if v is string:
        return Ok(None)
    try:
        print(try risky(v))
    catch e:
        print(v + 10)
    print(v + 1)
    return Ok(None)

fn assigned(start: Union[int64, string]) -> Result[None, string]:
    let v: Union[int64, string] = start
    if v is string:
        return Ok(None)
    try:
        print(try risky(v))
        v := 'new'
        print(v == 'new')
    catch e:
        print(v == 3)
    finally:
        print(`{v}`)
    print(v == 1)
    print(`{v}`)
    return Ok(None)

fn looped(v: Union[int64, string]) -> None:
    for i in 0..2:
        try:
            if v is string:
                continue
            if v == 1:
                break
            print(v)
        finally:
            print(v == 1)
        print(v == 2)
    print(v == 2)
    loop:
        if v is string:
            break
        print(v + 1)
        break
    print(v == 2)
    unsafe:
        if v is string:
            return
        print(v + 5)
    print(v == 2)

fn main() -> None:
    let cases: list[Union[int64, string]] = [1, 'a', 2, 3]
    for v in cases:
        print(fin(v))
        let rcaught = caught(v)
        let rbefore = before(v)
        let rassigned = assigned(v)
        looped(v)
"""
    # The calls with 1, with 'a', with 2, and with 3, which `risky` refuses.
    expected = """
    2 3 true true 4 1 false 1 1 2 1 true new false new true false 2 false 6 false fin-a false text-a
    false false false false 3 4 false false 5 2 false 2 2 3 2 true new false new 2 false true 2
    false true true 3 true 7 true 4 5 false false 6 true bad 4 true 3 13 4 true 3 false 3 3 false
    false 3 false false false 4 false 8 false
    """
    run_with_asan(tmp_path, source, words(expected))


def test_the_same_where_the_function_performs(tmp_path: Path) -> None:
    source = """effect Ask:
    fn ask(x: int64) -> int64:
        ...
fn f(v: Union[int64, string]) -> None & {Ask}:
    try:
        if v is string:
            return
        print(v + perform Ask.ask(v))
        if v == 2:
            return
    finally:
        print(v == 1)
        if v is int64:
            print(v + 1)
    print(v == 1)
    print(perform Ask.ask(3))
    print(v == 1)
fn main() -> None:
    let vs: list[Union[int64, string]] = [1, 'a', 2]
    for v in vs:
        handle f(v):
            effect Ask.ask(x) => resume x
"""
    expected = """
    2 true 2 true 3 true true 2 false 4 false 3 false 3
    """
    run_with_asan(tmp_path, source, words(expected))
