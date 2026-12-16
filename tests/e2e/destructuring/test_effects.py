"""Effectful destructuring bindings and assignments for docs/examples/02-intermediate/18-destructuring.sl."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan


pytestmark = [pytest.mark.e2e, E2E_SKIP]


def test_destructuring_declaration_applies_each_resumed_result(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    let (left, right) = (perform Choice.pick(), 10)
    return left + right

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick():
            let first: int32 = resume 1
            let second: int32 = resume 2
            return first + second
    print(result)
""",
        "23\n",
    )


def test_destructuring_assignment_applies_each_resumed_result(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    let left = 0
    let right = 0
    (left, right) := (perform Choice.pick(), 10)
    return left + right

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick():
            let first: int32 = resume 1
            let second: int32 = resume 2
            return first + second
    print(result)
""",
        "23\n",
    )


def test_aborted_destructuring_assignment_does_not_publish_partial_values(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    let left = 1
    let right = 2
    try:
        (left, right) := (9, perform Choice.pick())
        return left + right
    finally:
        print(left)
        print(right)

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick():
            abort 7
    print(result)
""",
        "1\n2\n7\n",
    )


def test_destructuring_releases_managed_prefix_when_handler_aborts(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    let (label, value) = (`prefix {1}`, perform Choice.pick())
    print(label)
    return value

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick():
            abort 7
    print(result)
""",
        "7\n",
    )


def test_destructuring_preserves_managed_prefix_across_resumes(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    let (label, value) = (`prefix {1}`, perform Choice.pick())
    print(label)
    return value

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick():
            let first: int32 = resume 1
            let second: int32 = resume 2
            return first + second
    print(result)
""",
        "prefix 1\nprefix 1\n3\n",
    )


def test_destructured_bindings_survive_a_later_effect(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    let (left, right) = (perform Choice.pick(), 10)
    let other = perform Choice.pick()
    return left + right + other

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick() => resume 1
    print(result)
""",
        "12\n",
    )


def test_rest_binding_after_effect_is_available_to_later_destructuring(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    let (head, ...tail) = (perform Choice.pick(), 2, 3)
    let (second, third) = tail
    return head + second + third

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick() => resume 1
    print(result)
""",
        "6\n",
    )
