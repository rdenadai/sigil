from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

import pytest


pytestmark = [
    pytest.mark.e2e,
    pytest.mark.skipif(
        shutil.which("llc") is None or shutil.which("cc") is None,
        reason="native compiler toolchain is required",
    ),
]

ROOT = Path(__file__).parents[2]


def run_program(tmp_path: Path, source: str) -> subprocess.CompletedProcess[str]:
    program = tmp_path / "program.sl"
    build_dir = tmp_path / "build"
    program.write_text(source)

    return subprocess.run(
        [sys.executable, "-m", "src.main", str(program), "--run", "--build-dir", str(build_dir)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )


def test_runtime_rejects_allocation_overflow(tmp_path: Path) -> None:
    harness = tmp_path / "runtime_overflow.c"
    executable = tmp_path / "runtime_overflow"
    harness.write_text(
        """#include <assert.h>
#include <stdint.h>
#include "runtime_internal.h"

extern void *sigil_list_i32_new(const int32_t *, uint64_t);
extern void *sigil_map_i32_i32_new(const int32_t *, const int32_t *, uint64_t);

int main(void) {
    uint64_t next = 0;
    assert(sigil_next_capacity(0, &next) && next == 4);
    assert(sigil_next_capacity(4, &next) && next == 8);
    assert(!sigil_next_capacity(SIZE_MAX / 2 + 1, &next));
    assert(sigil_list_i32_new(NULL, SIZE_MAX) == NULL);
    assert(sigil_map_i32_i32_new(NULL, NULL, SIZE_MAX) == NULL);
    return 0;
}
""",
    )
    compile_result = subprocess.run(
        [
            shutil.which("cc") or "cc",
            "-std=c11",
            "-Wall",
            "-Wextra",
            "-Werror",
            "-I",
            str(ROOT / "src" / "runtime"),
            str(harness),
            str(ROOT / "src" / "runtime" / "lists.c"),
            str(ROOT / "src" / "runtime" / "maps.c"),
            "-o",
            str(executable),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert compile_result.returncode == 0, compile_result.stderr
    result = subprocess.run([str(executable)], capture_output=True, text=True, check=False)
    assert result.returncode == 0, result.stderr


def test_native_compiler_executes_arithmetic_and_conditionals(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn answer(value: int32) -> int32:
    if value == 42:
        return value
    else:
        return 0

fn main() -> int32:
    return answer(42)
""",
    )

    assert result.returncode == 42, result.stderr


def test_native_compiler_executes_class_dispatch(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Counter:
    value: int32 = 0

    fn new(initial: int32) -> Counter:
        self.value = initial
        return self

    fn current() -> int32:
        return self.value

fn main() -> int32:
    let counter: Counter = Counter(42)
    return counter.current()
""",
    )

    assert result.returncode == 42, result.stderr


def test_native_compiler_executes_map_get_and_set(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> int32:
    let values: map[int32, int32] = {1: 10}
    values.set(1, 42)
    return values.get(1, 0)
""",
    )

    assert result.returncode == 42, result.stderr


def test_native_compiler_executes_list_mutation_and_access(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> int32:
    let values: list[int32] = [7]
    values.append(35)
    return values.get(0) + values.get(1)
""",
    )

    assert result.returncode == 42, result.stderr


def test_native_compiler_executes_string_map_growth_and_fallback(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> int32:
    let values: map[string, int32] = {'first': 1}
    values.set('second', 35)
    return values.get('second', 0) + values.get('missing', 7)
""",
    )

    assert result.returncode == 42, result.stderr


def test_native_compiler_executes_captured_lambda_and_callable(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> int32:
    let offset: int32 = 1
    let adjust: Callable = lambda value: int32 -> int32 => value + offset
    return adjust(41)
""",
    )

    assert result.returncode == 42, result.stderr


def test_native_compiler_executes_inherited_override_and_super(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Base:
    value: int32 = 40

    fn current() -> int32:
        return self.value

class Child(Base):
    override fn current() -> int32:
        return super.current() + 2

fn main() -> int32:
    let child: Child = Child()
    return child.current()
""",
    )

    assert result.returncode == 42, result.stderr


def test_native_compiler_executes_float_comparison(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> int32:
    let value: float32 = 84.0 / 2.0
    if value == 42.0:
        return 42
    else:
        return 0
""",
    )

    assert result.returncode == 42, result.stderr


def test_native_compiler_executes_static_method(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Math:
    static fn answer() -> int32:
        return 42

fn main() -> int32:
    return Math.answer()
""",
    )

    assert result.returncode == 42, result.stderr


def test_native_compiler_executes_bool_list_access(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> int32:
    let flags: list[bool] = [true]
    if flags.get(0):
        return 42
    else:
        return 0
""",
    )

    assert result.returncode == 42, result.stderr


def test_native_compiler_executes_float32_list_growth(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> int32:
    let values: list[float32] = [1.0]
    values.append(41.0)
    if values.get(1) == 41.0:
        return 42
    else:
        return 0
""",
    )

    assert result.returncode == 42, result.stderr


def test_native_compiler_retains_aliased_list(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> int32:
    let first: list[int32] = [42]
    let second: list[int32] = first
    return second.get(0)
""",
    )

    assert result.returncode == 42, result.stderr


def test_native_compiler_retains_aliased_i32_set(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> int32:
    let first: set[int32] = {42}
    let second: set[int32] = first
    return 42
""",
    )

    assert result.returncode == 42, result.stderr


def test_native_compiler_links_all_set_retain_variants(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn use_f64(values: set[float64]) -> int32:
    return 42

fn use_bool(values: set[bool]) -> int32:
    return 42

fn main() -> int32:
    let f64_values: set[float64] = {42.0}
    let bool_values: set[bool] = {true}
    return use_f64(f64_values) + use_bool(bool_values) - 42
""",
    )

    assert result.returncode == 42, result.stderr


def test_native_compiler_links_all_map_retain_variants(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn use_i64(values: map[int64, int64]) -> int32:
    return 42

fn use_f64(values: map[float64, float64]) -> int32:
    return 42

fn use_bool(values: map[bool, bool]) -> int32:
    return 42

fn main() -> int32:
    let i64_values: map[int64, int64] = {1: 42}
    let f64_values: map[float64, float64] = {1.0: 42.0}
    let bool_values: map[bool, bool] = {true: true}
    return use_i64(i64_values) + use_f64(f64_values) + use_bool(bool_values) - 84
""",
    )

    assert result.returncode == 42, result.stderr


def test_native_compiler_reassigns_managed_parameter_without_dangling_alias(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn replace(values: list[int32]) -> int32:
    values = [1]
    return 0

fn main() -> int32:
    let values: list[int32] = [42]
    replace(values)
    return values.get(0)
""",
    )

    assert result.returncode == 42, result.stderr


def test_native_compiler_preserves_parameter_reassignment_after_branch(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn replace(values: list[int32], enabled: bool) -> int32:
    if enabled:
        values = [42]
    return values.get(0)

fn main() -> int32:
    let values: list[int32] = [7]
    return replace(values, true)
""",
    )

    assert result.returncode == 42, result.stderr


def test_native_compiler_accepts_managed_temporary_argument(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn first(values: list[int32]) -> int32:
    return values.get(0)

fn main() -> int32:
    return first([42])
""",
    )

    assert result.returncode == 42, result.stderr


def test_native_compiler_releases_previous_owned_value_on_assignment(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> int32:
    let values: list[int32] = [7]
    values = [42]
    return values.get(0)
""",
    )

    assert result.returncode == 42, result.stderr


def test_native_compiler_returns_managed_list_value(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn make_values() -> list[int32]:
    let values: list[int32] = [42]
    return values

fn main() -> int32:
    let values: list[int32] = make_values()
    return values.get(0)
""",
    )

    assert result.returncode == 42, result.stderr


def test_native_compiler_returns_managed_map_value(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn make_values() -> map[int32, int32]:
    let values: map[int32, int32] = {1: 42}
    return values

fn main() -> int32:
    let values: map[int32, int32] = make_values()
    return values.get(1, 0)
""",
    )

    assert result.returncode == 42, result.stderr


def test_native_compiler_reassigns_managed_class_parameter(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Value:
    value: int32 = 42

fn replace(value: Value) -> int32:
    value = Value()
    return 0

fn main() -> int32:
    let value: Value = Value()
    replace(value)
    return value.value
""",
    )

    assert result.returncode == 42, result.stderr


def test_native_compiler_does_not_release_uninitialized_branch_local(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> int32:
    if false:
        let values: list[int32] = [42]
        return values.get(0)
    else:
        return 42
""",
    )

    assert result.returncode == 42, result.stderr


def test_native_compiler_releases_fallthrough_branch_local(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> int32:
    if true:
        let values: list[int32] = [42]
    return 42
""",
    )

    assert result.returncode == 42, result.stderr


def test_native_compiler_does_not_release_untaken_branch_closure(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> int32:
    if false:
        let offset: int32 = 1
        let adjust: Callable = lambda value: int32 -> int32 => value + offset
        return adjust(41)
    else:
        return 42
""",
    )

    assert result.returncode == 42, result.stderr




def test_native_compiler_retains_aliased_map(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> int32:
    let first: map[int32, int32] = {1: 42}
    let second: map[int32, int32] = first
    return second.get(1, 0)
""",
    )

    assert result.returncode == 42, result.stderr


def test_native_compiler_retains_aliased_class(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Value:
    value: int32 = 42

fn main() -> int32:
    let first: Value = Value()
    let second: Value = first
    return second.value
""",
    )

    assert result.returncode == 42, result.stderr


def test_native_compiler_uses_bool_list_value_in_assignment_and_return(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn first(values: list[bool]) -> bool:
    return values.get(0)

fn main() -> int32:
    let flag: bool = first([true])
    if flag == true:
        return 42
    else:
        return 0
""",
    )

    assert result.returncode == 42, result.stderr


def test_native_compiler_reassigns_owned_alias_without_dangling_value(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> int32:
    let first: list[int32] = [7]
    let second: list[int32] = [42]
    first = second
    return first.get(0)
""",
    )

    assert result.returncode == 42, result.stderr


def test_native_compiler_reassigns_owned_map_alias(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> int32:
    let first: map[int32, int32] = {1: 7}
    let second: map[int32, int32] = {1: 42}
    first = second
    return first.get(1, 0)
""",
    )

    assert result.returncode == 42, result.stderr


def test_native_compiler_reassigns_owned_class_alias(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Value:
    value: int32 = 42

fn main() -> int32:
    let first: Value = Value()
    let second: Value = Value()
    first = second
    return first.value
""",
    )

    assert result.returncode == 42, result.stderr


def test_native_compiler_handles_nested_managed_branches(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> int32:
    if true:
        let outer: list[int32] = [42]
        if false:
            let inner: list[int32] = [7]
            return inner.get(0)
        return outer.get(0)
    else:
        return 0
""",
    )

    assert result.returncode == 42, result.stderr


def test_native_compiler_releases_taken_branch_closure(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn main() -> int32:
    if true:
        let offset: int32 = 1
        let adjust: Callable = lambda value: int32 -> int32 => value + offset
    return 42
""",
    )

    assert result.returncode == 42, result.stderr


def test_native_compiler_returns_managed_value_from_method(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Factory:
    fn values() -> list[int32]:
        let result: list[int32] = [42]
        return result

fn main() -> int32:
    let factory: Factory = Factory()
    let values: list[int32] = factory.values()
    return values.get(0)
""",
    )

    assert result.returncode == 42, result.stderr


def test_native_compiler_retains_self_return_from_non_constructor_method(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Value:
    value: int32 = 42

    fn same() -> Value:
        return self

fn main() -> int32:
    let value: Value = Value()
    let same: Value = value.same()
    return same.value
""",
    )

    assert result.returncode == 42, result.stderr


def test_native_compiler_owns_managed_static_method_parameter(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Reader:
    static fn first(values: list[int32]) -> int32:
        return values.get(0)

fn main() -> int32:
    return Reader.first([42])
""",
    )

    assert result.returncode == 42, result.stderr
