"""Exercise lexical closures in the native backend."""

from pathlib import Path

import pytest

from tests.frontend.test_native_objects import build_and_run


@pytest.mark.e2e
def test_native_local_functions_capture_escape_and_recurse(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """class Counter:
    pub value: int32 = 0
fn make(offset: int32) -> Callable[int32, int32]:
    fn add(value: int32) -> int32:
        return offset + value
    return add
fn main():
    let prefix = 'count: '
    let counter = Counter()
    fn bump(by: int32) -> int32:
        counter.value += by
        return counter.value
    fn recurse(count: int32) -> int32:
        if count == 0:
            return 0
        return count + recurse(count - 1)
    fn announce():
        print(prefix)
    fn twice(by: int32) -> int32:
        print(bump(by))
        return bump(by)
    let moved = make(8)
    announce()
    print(moved(3))
    print(recurse(4))
    print(twice(2))
    print(counter.value)
"""
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (0, "count: \n11\n10\n2\n4\n4\n", "")


@pytest.mark.e2e
def test_native_local_defaults_keep_the_defining_scope(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """class Counter:
    pub value: int32 = 0
fn main():
    let step = 5
    let counter = Counter()
    fn advance(amount: int32 = step, extra: int32 = amount + 1):
        counter.value += amount + extra
    fn twice(step: int32):
        advance()
        advance(extra=step, amount=step + 1)
    twice(2)
    print(counter.value)
"""
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (0, "16\n", "")


@pytest.mark.e2e
def test_native_local_generics_follow_nested_specializations(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """fn wrapper[T](base: T) -> Callable[bool, T]:
    fn choose[U](part: U, remaining: int32 = 2) -> T:
        if remaining == 0:
            print(part)
            return base
        return choose('inner', remaining - 1)
    fn run(enabled: bool) -> T:
        return choose(enabled)
    return run

fn main():
    fn identity[Item](value: Item) -> Item:
        return value
    let integer_identity: Callable[int32, int32] = identity[int32]
    let text_identity: Callable[string, string] = identity[string]
    print(integer_identity(3))
    print(text_identity('text'))
    print(identity(true))
    let kept = wrapper('captured')
    print(kept(true))
    let numbered = wrapper(9)
    print(numbered(false))
    fn twice[S](value: S) -> S:
        fn forward[V](copy: V) -> V:
            return identity[V](copy)
        let callback: Callable[S, S] = identity[S]
        return forward[S](callback(value))
    print(twice(5))
    print(twice('nested'))
"""
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (
        0,
        "3\ntext\ntrue\ninner\ncaptured\ninner\n9\n5\nnested\n",
        "",
    )
