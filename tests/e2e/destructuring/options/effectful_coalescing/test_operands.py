"""Suspending coalescing operands and assignments for docs/examples/02-intermediate/18-destructuring.sl."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan


pytestmark = [pytest.mark.e2e, E2E_SKIP]


def test_effectful_coalesce_left_and_fallback_preserve_short_circuit(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn left() -> Option[int32]:
        ...
    fn fallback() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    let value = perform Choice.left() ?? perform Choice.fallback()
    return value

fn main() -> None:
    let present: int32 = handle choose():
        effect Choice.left() => resume 4
        effect Choice.fallback():
            print('unexpected')
            return resume 9
    print(present)
    let absent: int32 = handle choose():
        effect Choice.left() => resume None
        effect Choice.fallback() => resume 9
    print(absent)
""",
        "4\n9\n",
    )


def test_effectful_coalesce_left_preserves_managed_values_across_resumes(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn left() -> Option[string]:
        ...
    fn fallback() -> string:
        ...

fn choose() -> string & {Choice}:
    let value = perform Choice.left() ?? perform Choice.fallback()
    return value

fn main() -> None:
    let result: string = handle choose():
        effect Choice.left():
            let first: string = resume `first {1}`
            let second: string = resume None
            print(first)
            return second
        effect Choice.fallback() => resume `second {2}`
    print(result)
""",
        "first 1\nsecond 2\n",
    )


def test_return_coalesce_with_effectful_left(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn left() -> Option[int32]:
        ...
    fn fallback() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    return perform Choice.left() ?? perform Choice.fallback()

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.left() => resume None
        effect Choice.fallback() => resume 7
    print(result)
""",
        "7\n",
    )


def test_effectful_coalesce_left_with_pure_fallback(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn left() -> Option[int32]:
        ...

fn choose() -> int32 & {Choice}:
    let value = perform Choice.left() ?? 7
    return value

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.left() => resume None
    print(result)
""",
        "7\n",
    )


def test_effectful_call_as_coalesce_left(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn left() -> Option[int32]:
        ...
    fn fallback() -> int32:
        ...

fn get_value() -> Option[int32] & {Choice}:
    return perform Choice.left()

fn choose() -> int32 & {Choice}:
    let value = get_value() ?? perform Choice.fallback()
    return value

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.left() => resume None
        effect Choice.fallback() => resume 7
    print(result)
""",
        "7\n",
    )


def test_effectful_call_as_coalesce_fallback(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn fallback() -> int32 & {Choice}:
    return perform Choice.pick()

fn choose(value: Option[int32]) -> int32 & {Choice}:
    let result = value ?? fallback()
    return result

fn main() -> None:
    let present: int32 = handle choose(4):
        effect Choice.pick():
            print('unexpected')
            return resume 1
    print(present)
    let absent: int32 = handle choose(None):
        effect Choice.pick() => resume 7
    print(absent)
""",
        "4\n7\n",
    )


def test_coalesce_assignment_with_effectful_fallback(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose(value: Option[int32]) -> int32 & {Choice}:
    let result = 1
    result := value ?? perform Choice.pick()
    return result

fn main() -> None:
    let result: int32 = handle choose(None):
        effect Choice.pick():
            let first: int32 = resume 2
            let second: int32 = resume 3
            return first + second
    print(result)
""",
        "5\n",
    )


def test_coalesce_managed_assignment_across_resumes(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> string:
        ...

fn choose(value: Option[string]) -> string & {Choice}:
    let result = `original {0}`
    result := value ?? perform Choice.pick()
    return result

fn main() -> None:
    let result: string = handle choose(None):
        effect Choice.pick():
            let first: string = resume `first {1}`
            let second: string = resume `second {2}`
            print(first)
            return second
    print(result)
""",
        "first 1\nsecond 2\n",
    )


def test_coalesce_assignment_does_not_publish_on_abort(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose(value: Option[int32]) -> int32 & {Choice}:
    let result = 1
    try:
        result := value ?? perform Choice.pick()
        return result
    finally:
        print(result)

fn main() -> None:
    let result: int32 = handle choose(None):
        effect Choice.pick():
            abort 7
    print(result)
""",
        "1\n7\n",
    )


def test_coalesce_member_assignment_with_effectful_fallback(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

class Box:
    value: int32 = 1

fn choose(box: Box, value: Option[int32]) -> int32 & {Choice}:
    box.value := value ?? perform Choice.pick()
    return box.value

fn main() -> None:
    let result: int32 = handle choose(Box(), None):
        effect Choice.pick() => resume 7
    print(result)
""",
        "7\n",
    )


def test_coalesce_managed_member_assignment_across_resumes(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> string:
        ...

class Box:
    value: string = 'original'

fn choose(box: Box, value: Option[string]) -> string & {Choice}:
    box.value := value ?? perform Choice.pick()
    return box.value

fn main() -> None:
    let result: string = handle choose(Box(), None):
        effect Choice.pick():
            let first: string = resume `first {1}`
            let second: string = resume `second {2}`
            print(first)
            return second
    print(result)
""",
        "first 1\nsecond 2\n",
    )


def test_coalesce_managed_member_assignment_does_not_publish_on_abort(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> string:
        ...

class Box:
    value: string = 'original'

fn choose(box: Box, value: Option[string]) -> string & {Choice}:
    try:
        box.value := value ?? perform Choice.pick()
        return box.value
    finally:
        print(box.value)

fn main() -> None:
    let result: string = handle choose(Box(), None):
        effect Choice.pick():
            abort `abort {1}`
    print(result)
""",
        "original\nabort 1\n",
    )


def test_coalesce_assignment_with_effectful_left_and_call_fallback(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn left() -> Option[int32]:
        ...
    fn pick() -> int32:
        ...

fn fallback() -> int32 & {Choice}:
    return perform Choice.pick()

fn choose() -> int32 & {Choice}:
    let result = 1
    result := perform Choice.left() ?? fallback()
    return result

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.left() => resume None
        effect Choice.pick() => resume 7
    print(result)
""",
        "7\n",
    )


def test_return_coalesce_with_effectful_call_fallback(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> string:
        ...

fn fallback() -> string & {Choice}:
    return perform Choice.pick()

fn choose(value: Option[string]) -> string & {Choice}:
    return value ?? fallback()

fn main() -> None:
    let result: string = handle choose(None):
        effect Choice.pick():
            let first: string = resume `first {1}`
            let second: string = resume `second {2}`
            print(first)
            return second
    print(result)
""",
        "first 1\nsecond 2\n",
    )
