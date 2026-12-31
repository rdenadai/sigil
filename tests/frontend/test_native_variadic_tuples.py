"""Check immutable variadic tuples through the standalone compiler."""

from pathlib import Path

import pytest

from tests.frontend.test_native_objects import build_and_run


@pytest.mark.e2e
def test_native_codegen_preserves_variadic_tuple_elements(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """fn words() -> tuple[string, ...]:
    let fixed = ('one', 'two')
    return fixed

fn main():
    let names: tuple[string, ...] = ('Ana', 'Bia')
    print(names)
    for index, name in names:
        print(`{index}: {name}`)
    print(len(names))
    print(len(words()))
    print(words())
    let same: tuple[string, ...] = ('Ana', 'Bia')
    let single: tuple[string, ...] = ('Ana',)
    print(names == same)
    print(names > single)
    print(single)
    let lists = [1, 2]
    let snapshot: tuple[list[int32], ...] = (lists,)
    lists.set(0, 9)
    print(snapshot)
""",
        encoding="utf-8",
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (
        0,
        "(Ana, Bia)\n0: Ana\n1: Bia\n2\n2\n(one, two)\ntrue\ntrue\n(Ana,)\n([1, 2],)\n",
        "",
    )


@pytest.mark.e2e
def test_native_list_spread_converts_frozen_variadic_tuples(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """fn main():
    let pair: tuple[int32, ...] = (3, 4)
    let source = [pair]
    let widened: list[tuple[float64, ...]] = [...source]
    let (head, ...tail) = widened.get(0)
    print(head == 3.0)
    print(source.get(0))
""",
        encoding="utf-8",
    )
    result = build_and_run(native_codegen, tmp_path)
    assert (result.returncode, result.stdout, result.stderr) == (0, "true\n(3, 4)\n", "")
