"""Effectful set iteration preserves cloned loop state."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan


pytestmark = [pytest.mark.e2e, E2E_SKIP]


def test_partial_handler_set_loop_continues_after_outer_resume(tmp_path: Path) -> None:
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

fn route(callback: Callable[int32] & {Choice}, values: set[int32]) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            for item in values:
                print(item)
                resume item
            return 99

fn main() -> None:
    let values: set[int32] = {7}
    let result: int32 = handle route(choose, values):
        effect Choice.first() => resume 0
        effect Choice.second() => resume 0
    print(result)
""",
        "7\n99\n",
    )


def test_effectful_set_iteration_resumes_each_branch(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose(values: set[int32]) -> int32 & {Choice}:
    let total: int32 = 0
    for value in values:
        let picked: int32 = perform Choice.pick()
        total := total + value + picked
    return total

fn main() -> None:
    let values: set[int32] = {1, 2}
    let result: int32 = handle choose(values):
        effect Choice.pick():
            let first: int32 = resume 1
            let second: int32 = resume 2
            return first + second
    print(result)
""",
        "24\n",
    )


def test_handle_set_literal_stages_effectful_element(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn prefix() -> int32:
    print('prefix')
    return 10

fn main() -> None:
    let values: set[int32] = handle {prefix(), perform Choice.pick()}:
        effect Choice.pick() => resume 2
    let total: int32 = 0
    for value in values:
        total := total + value
    print(total)
""",
        "prefix\n12\n",
    )


def test_handle_map_literal_stages_effectful_value_after_key(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn prefix() -> int32:
    print('prefix')
    return 10

fn main() -> None:
    let values: map[int32, int32] = handle {prefix(): perform Choice.pick()}:
        effect Choice.pick() => resume 2
    print(values.get(10, 0))
""",
        "prefix\n2\n",
    )


def test_handle_map_literal_retains_managed_keys_per_clone(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn read() -> string:
        ...

fn key() -> string:
    print('prefix')
    return 'owned'

fn main() -> None:
    let values: map[string, string] = handle {key(): perform Choice.read()}:
        effect Choice.read():
            let first: map[string, string] = resume 'one'
            let second: map[string, string] = resume 'two'
            return first
    let lookup: string = 'owned'
    let missing: string = 'missing'
    let selected: string = values.get(lookup, missing)
    print(selected)
""",
        "prefix\none\n",
    )


def test_handle_map_literal_accepts_performed_key(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn read() -> string:
        ...

fn main() -> None:
    let values: map[string, int32] = handle {perform Choice.read(): 2}:
        effect Choice.read() => resume 'owned'
    let lookup: string = 'owned'
    print(values.get(lookup, 0))
""",
        "2\n",
    )


def test_map_literal_perform_propagates_through_function(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> map[int32, int32] & {Choice}:
    return {10: perform Choice.pick()}

fn main() -> None:
    let values: map[int32, int32] = handle choose():
        effect Choice.pick():
            let first: map[int32, int32] = resume 1
            let second: map[int32, int32] = resume 2
            return first
    print(values.get(10, 0))
""",
        "1\n",
    )


def test_effectful_string_set_iteration_releases_copied_items(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose(values: set[string]) -> int32 & {Choice}:
    let total: int32 = 0
    for item in values:
        let picked: int32 = perform Choice.pick()
        total := total + int32(len(item)) + picked
    return total

fn main() -> None:
    let values: set[string] = {'a', 'bb'}
    let result: int32 = handle choose(values):
        effect Choice.pick():
            let first: int32 = resume 1
            let second: int32 = resume 2
            return first + second
    print(result)
""",
        "24\n",
    )
