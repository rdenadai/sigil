"""Effectful fixed array iteration retains cloned state."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan


pytestmark = [pytest.mark.e2e, E2E_SKIP]


def test_partial_handler_array_loop_continues_after_outer_resume(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    let first: int32 = perform Choice.first()
    let second: int32 = perform Choice.second()
    return first + second

fn route(callback: Callable[int32] & {Choice}, values: array[int32, 2]) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            for item in values:
                print(item)
                resume item
            return 99

fn main() -> None:
    let values: array[int32, 2] = ![1, 2]
    let result: int32 = handle route(choose, values):
        effect Choice.first() => resume 0
        effect Choice.second() => resume 0
    print(result)
""",
        "1\n2\n99\n",
    )


def test_effectful_array_iteration_retains_resumed_index(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose(values: array[int32, 2]) -> int32 & {Choice}:
    let total: int32 = 0
    for index, value in values:
        let picked: int32 = perform Choice.pick()
        total := total + int32(index) + value + picked
    return total

fn main() -> None:
    let values: array[int32, 2] = ![1, 2]
    let result: int32 = handle choose(values):
        effect Choice.pick():
            let first: int32 = resume 1
            let second: int32 = resume 2
            return first + second
    print(result)
""",
        "28\n",
    )


def test_handle_array_literal_stages_effectful_element(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn prefix() -> int32:
    print('prefix')
    return 10

fn main() -> None:
    let values: array[int32, 2] = handle ![prefix(), perform Choice.pick()]:
        effect Choice.pick() => resume 2
    for value in values:
        print(value)
""",
        "prefix\n10\n2\n",
    )


def test_handle_managed_array_literal_retains_cloned_items(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn read() -> string:
        ...

fn prefix() -> string:
    print('prefix')
    return 'owned'

fn main() -> None:
    let values: array[string, 2] = handle ![prefix(), perform Choice.read()]:
        effect Choice.read():
            let first: array[string, 2] = resume 'one'
            let second: array[string, 2] = resume 'two'
            return first
    for value in values:
        print(value)
""",
        "prefix\nowned\none\n",
    )


def test_effectful_string_array_iteration_releases_copied_items(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose(values: array[string, 2]) -> int32 & {Choice}:
    let total: int32 = 0
    for item in values:
        let picked: int32 = perform Choice.pick()
        total := total + int32(len(item)) + picked
    return total

fn main() -> None:
    let values: array[string, 2] = !['a', 'bb']
    let result: int32 = handle choose(values):
        effect Choice.pick():
            let first: int32 = resume 1
            let second: int32 = resume 2
            return first + second
    print(result)
""",
        "24\n",
    )
