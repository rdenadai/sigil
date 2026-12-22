"""Calls with an omitted effectful default capture the binding each argument uses."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan


pytestmark = [pytest.mark.e2e, E2E_SKIP]


def test_default_captures_the_binding_in_scope_not_a_sibling_name(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: sibling scopes reuse a name with another type.
    source = """effect Choice:
    fn pick() -> int32:
        ...

fn size(a: list[string], b: int32 = perform Choice.pick()) -> int32:
    return int32(len(a)) + b

fn go(flag: bool, text: string) -> int32 & {Choice}:
    if flag:
        let v: string = `x:{text}`
        print(v)
    let v: list[string] = [text, text]
    return size(v)

fn main() -> None:
    let text: string = input()
    let r: int32 = handle go(true, text):
        effect Choice.pick():
            let a: int32 = resume 10
            let b: int32 = resume 20
            return a + b
    print(r)
"""
    run_with_asan(tmp_path, source, "x:abc\n34\n", input_data="abc\n")


def test_default_captures_a_scalar_after_a_string_of_the_same_name(tmp_path: Path) -> None:
    source = """effect Choice:
    fn pick() -> int32:
        ...

fn add(a: int32, b: int32 = perform Choice.pick()) -> int32:
    return a + b

fn go(flag: bool) -> int32 & {Choice}:
    if flag:
        let v: string = 'x'
        print(v)
    let v: int32 = 5
    return add(v)

fn main() -> None:
    let r: int32 = handle go(true):
        effect Choice.pick() => resume 10
    print(r)
"""
    run_with_asan(tmp_path, source, "x\n15\n", input_data="abc\n")


def test_default_captures_the_receiver_in_scope_not_a_sibling_name(tmp_path: Path) -> None:
    source = """effect Choice:
    fn pick() -> int32:
        ...

class Limits:
    pub size: int32
    fn new(size: int32):
        self.size = size

fn add(a: int32, b: int32 = perform Choice.pick()) -> int32:
    return a + b

fn go(flag: bool, text: string) -> int32 & {Choice}:
    if flag:
        let v: string = `x:{text}`
        print(v)
    let v: Limits = Limits(5)
    return add(v.size)

fn main() -> None:
    let text: string = input()
    let r: int32 = handle go(true, text):
        effect Choice.pick() => resume 10
    print(r)
"""
    run_with_asan(tmp_path, source, "x:abc\n15\n", input_data="abc\n")


def test_default_captures_a_loop_variable(tmp_path: Path) -> None:
    source = """effect Choice:
    fn pick() -> int32:
        ...

fn add(a: int32, b: int32 = perform Choice.pick()) -> int32:
    return a + b

fn go(n: int32) -> int32 & {Choice}:
    let total: int32 = 0
    for i in 0..n:
        let r: int32 = add(i)
        total := total + r
    return total

fn main() -> None:
    let r: int32 = handle go(3):
        effect Choice.pick() => resume 10
    print(r)
"""
    run_with_asan(tmp_path, source, "33\n")
