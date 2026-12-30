"""Static requirements as values. Coverage: docs/examples/03-advanced/16k-default-parse-bounds.sl."""

from pathlib import Path

import pytest

from tests.frontend.test_native_objects import build_and_run


@pytest.mark.e2e
def test_bound_primitive_methods_use_the_concrete_type(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """fn upper[T: Bounded]() -> T:
    let high = T.highest
    return high()

fn read[T: Parsable](text: string) -> Result[T, string]:
    let parse = T.parse
    return parse(text)

fn main():
    print(upper[byte]())
    print(upper[int32]())
    print(read[int32]('42'))
    print(read[string]('é'))
""",
        encoding="utf-8",
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (0, "255\n2147483647\nOk(42)\nOk(é)\n", "")


@pytest.mark.e2e
def test_bound_default_constructs_independent_derived_records(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """@derive(Default)
record Bucket[A]:
    items: list[A]

fn make[T: Default]() -> T:
    let factory = T.default
    return factory()

fn main():
    let first = make[Bucket[int32]]()
    let second = make[Bucket[int32]]()
    first.items.append(42)
    print(first.items.len())
    print(second.items.len())
    print(make[int32]())
"""
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (0, "1\n0\n0\n", "")


@pytest.mark.e2e
def test_bound_static_method_uses_inherited_owner(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """protocol Scale:
    static fn scale(amount: int32) -> int32

class Base:
    pub static fn scale(amount: int32) -> int32:
        return amount * 2

class Child(Base):
    pub label: string = 'child'

fn apply[T: Scale](amount: int32) -> int32:
    let transform = T.scale
    return transform(amount)

fn main():
    print(apply[Child](21))
"""
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (0, "42\n", "")
