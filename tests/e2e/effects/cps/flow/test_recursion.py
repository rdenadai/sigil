"""Native recursive effectful calls with suspension before recursion."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan


pytestmark = [pytest.mark.e2e, E2E_SKIP]


def test_recursive_effectful_call_performs_before_recursing(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose(remaining: int32) -> int32 & {Choice}:
    if remaining == 0:
        return 0
    let picked: int32 = perform Choice.pick()
    return picked + choose(remaining - 1)

fn main() -> None:
    let result: int32 = handle choose(3):
        effect Choice.pick() => resume 2
    print(result)
""",
        "6\n",
    )


def test_recursive_effectful_call_clones_nested_branches(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose(remaining: int32) -> int32 & {Choice}:
    if remaining == 0:
        return 0
    let picked: int32 = perform Choice.pick()
    return picked + choose(remaining - 1)

fn main() -> None:
    let result: int32 = handle choose(2):
        effect Choice.pick():
            let first: int32 = resume 1
            let second: int32 = resume 2
            print(first)
            print(second)
            return first + second
    print(result)
""",
        "2\n3\n3\n4\n5\n7\n12\n",
    )


def test_mutual_recursive_effectful_calls_resume_at_base_case(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn even(remaining: int32) -> int32 & {Choice}:
    if remaining == 0:
        return perform Choice.pick()
    return odd(remaining - 1)

fn odd(remaining: int32) -> int32 & {Choice}:
    if remaining == 0:
        return perform Choice.pick()
    return even(remaining - 1)

fn main() -> None:
    let result: int32 = handle even(3):
        effect Choice.pick() => resume 7
    print(result)
""",
        "7\n",
    )
