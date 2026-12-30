"""Check native callable placement when the receiving type promises purity."""

import json
from pathlib import Path
import subprocess

import pytest

from tests.frontend.test_native_objects import build_and_run


@pytest.mark.e2e
def test_native_pure_callable_accepts_a_proven_named_function(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """fn add_one(value: int64) -> int64:
    return value + 1

pure fn apply(change: Callable[int64, int64] & {}, value: int64) -> int64:
    return change(value)

fn main():
    let retained: Callable[int64, int64] & {} = add_one
    print(apply(retained, 40))
    print(apply(add_one, 41))
    print(apply(lambda value => value + 1, 42))
""",
        encoding="utf-8",
    )
    run = build_and_run(native_codegen, tmp_path)
    assert (run.returncode, run.stdout, run.stderr) == (0, "41\n42\n43\n", "")


def test_native_pure_callable_rejects_a_function_that_reads_module_state(native_codegen: Path, tmp_path: Path) -> None:
    source = tmp_path / "main.sl"
    source.write_text(
        """let counter: int64 = 1

fn add_counter(value: int64) -> int64:
    return value + counter

fn apply(change: Callable[int64, int64] & {}, value: int64) -> int64:
    return change(value)

fn main():
    counter := 2
    print(apply(add_counter, 41))
""",
        encoding="utf-8",
    )
    run = subprocess.run(
        [native_codegen, "check", "--format=json", source],
        text=True,
        capture_output=True,
        check=True,
        timeout=20,
    )
    issues = json.loads(run.stdout)["diagnostics"]
    assert len(issues) == 1
    issue = issues[0]
    assert (issue["code"], issue["line"], issue["column"]) == ("E0393", 11, 17)
    assert "reads the module variable 'counter'" in issue["message"]


@pytest.mark.e2e
def test_native_pure_protocol_proves_the_class_implementation(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """protocol Adjust:
    pure fn change(self, value: int64) -> int64

class Offset:
    pub fn change(self, value: int64) -> int64:
        return value + 1

pure fn apply(adjust: Adjust, value: int64) -> int64:
    return adjust.change(value)

fn main():
    print(apply(Offset(), 41))
""",
        encoding="utf-8",
    )
    run = build_and_run(native_codegen, tmp_path)
    assert (run.returncode, run.stdout, run.stderr) == (0, "42\n", "")


def test_native_pure_protocol_rejects_an_impure_subclass_override(native_codegen: Path, tmp_path: Path) -> None:
    source = tmp_path / "main.sl"
    source.write_text(
        """let counter: int64 = 1

protocol Adjust:
    pure fn change(self, value: int64) -> int64

class Offset:
    pub fn change(self, value: int64) -> int64:
        return value + 1

class Stateful(Offset):
    pub override fn change(self, value: int64) -> int64:
        return value + counter

fn apply(adjust: Adjust, value: int64) -> int64:
    return adjust.change(value)

fn main():
    counter := 2
    let base: Offset = Stateful()
    print(apply(base, 41))
""",
        encoding="utf-8",
    )
    run = subprocess.run(
        [native_codegen, "check", "--format=json", source],
        text=True,
        capture_output=True,
        check=True,
        timeout=20,
    )
    issues = json.loads(run.stdout)["diagnostics"]
    assert len(issues) == 1
    assert issues[0]["code"] == "E0393"
    assert "'Stateful.change' is not pure" in issues[0]["message"]


@pytest.mark.e2e
def test_native_pure_function_can_read_a_collection_field(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """class Bag:
    pub numbers: list[int64] = [2, 3]

pure fn total(bag: Bag) -> int64:
    let sum: int64 = 0
    for number in bag.numbers:
        sum += number
    return sum

fn main():
    print(total(Bag()))
""",
        encoding="utf-8",
    )
    run = build_and_run(native_codegen, tmp_path)
    assert (run.returncode, run.stdout, run.stderr) == (0, "5\n", "")


def test_native_pure_function_rejects_mutating_a_borrowed_field(native_codegen: Path, tmp_path: Path) -> None:
    source = tmp_path / "main.sl"
    source.write_text(
        """class Bag:
    pub numbers: list[int64] = []

pure fn corrupt(bag: Bag) -> None:
    bag.numbers.append(3)

fn main():
    corrupt(Bag())
""",
        encoding="utf-8",
    )
    run = subprocess.run(
        [native_codegen, "check", "--format=json", source],
        text=True,
        capture_output=True,
        check=True,
        timeout=20,
    )
    issues = json.loads(run.stdout)["diagnostics"]
    assert issues and issues[0]["stage"] == "analyzer"


@pytest.mark.e2e
def test_native_pure_function_sorts_a_fresh_list(native_codegen: Path, tmp_path: Path) -> None:
    (tmp_path / "main.sl").write_text(
        """pure fn ordered(values: list[int64]) -> list[int64]:
    let copy = [...values]
    copy.sort()
    return copy

fn main():
    let data: list[int64] = [3, 1, 2]
    print(ordered(data))
    print(data)
""",
        encoding="utf-8",
    )
    run = build_and_run(native_codegen, tmp_path)
    assert (run.returncode, run.stdout, run.stderr) == (0, "[1, 2, 3]\n[3, 1, 2]\n", "")


@pytest.mark.e2e
def test_recursive_enum_parts_keep_their_pure_obligations(native_codegen: Path, tmp_path: Path) -> None:
    source = tmp_path / "main.sl"
    source.write_text(
        """enum E[T]:
    N { value: int64 } -> E[int64]
    M { keys: list[T], v: T } -> E[map[T, int64]]
    L { items: list[E[T]] } -> E[list[T]]
pure fn build[T](e: E[T]) -> T:
    return match e:
        N { value } => value
        M { keys, v } => {v: 1}
        L { items } => all_of(items)
pure fn all_of[T](items: list[E[T]]) -> list[T]:
    let built: list[T] = []
    for item in items:
        built.append(build(item))
    return built
print(build(E.L { items: [E.N { value: 1 }] }))
print(build(E.L { items: [E.M { keys: ['a'], v: 'b' }] }))
""",
        encoding="utf-8",
    )
    run = subprocess.run(
        [native_codegen, "check", "--format=json", source],
        capture_output=True,
        text=True,
        check=True,
        timeout=30,
    )
    assert json.loads(run.stdout)["diagnostics"] == []
