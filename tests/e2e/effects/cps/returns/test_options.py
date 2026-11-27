"""Optional effect values in synchronous continuations."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan


pytestmark = [pytest.mark.e2e, E2E_SKIP]


@pytest.mark.parametrize("answer", ["2", "None"])
def test_option_operation_returns_through_handler(tmp_path: Path, answer: str) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> Option[int32]:
        ...

fn choose() -> Option[int32] & {Choice}:
    return perform Choice.pick()

fn main() -> None:
    let value: Option[int32] = handle choose():
        effect Choice.pick() => resume ANSWER
    let expected: Option[int32] = ANSWER
    print(value == expected)
""".replace("ANSWER", answer),
        "true\n",
    )


def test_option_string_operation_keeps_managed_multishot_result(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> Option[string]:
        ...

fn choose() -> Option[string] & {Choice}:
    let picked: Option[string] = perform Choice.pick()
    return picked

fn main() -> None:
    let value: Option[string] = handle choose():
        effect Choice.pick():
            let first: Option[string] = resume 'owned'
            let second: Option[string] = resume None
            return first
    let expected: Option[string] = 'owned'
    print(value == expected)
""",
        "true\n",
    )


def test_option_string_operation_retains_borrowed_resume_value(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> Option[string]:
        ...

fn choose() -> Option[string] & {Choice}:
    return perform Choice.pick()

fn main() -> None:
    let label: string = 'owned'
    let value: Option[string] = handle choose():
        effect Choice.pick() => resume label
    let expected: Option[string] = label
    print(value == expected)
""",
        "true\n",
    )


def test_option_string_handle_can_abort_with_owned_value(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> Option[string]:
        ...

fn choose() -> Option[string] & {Choice}:
    return perform Choice.pick()

fn main() -> None:
    let value: Option[string] = handle choose():
        effect Choice.pick() => abort 'fallback'
    let expected: Option[string] = 'fallback'
    print(value == expected)
""",
        "true\n",
    )


@pytest.mark.parametrize("answer", ["label", "None"])
def test_option_abort_retains_borrowed_payload_after_outer_perform(tmp_path: Path, answer: str) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...

fn choose() -> Option[string] & {Choice}:
    perform Choice.first()
    let value: Option[string] = 'unused'
    return value

fn route(callback: Callable[Option[string]] & {Choice}, label: string) -> Option[string] & {Choice}:
    return handle callback():
        effect Choice.first():
            let ignored: int32 = perform Choice.second()
            abort ANSWER

fn main() -> None:
    let label: string = input()
    let result: Option[string] = handle route(choose, label):
        effect Choice.first() => resume 0
        effect Choice.second() => resume 1
    let expected: Option[string] = ANSWER
    print(result == expected)
""".replace("ANSWER", answer),
        "true\n",
        input_data="owned\n",
    )


def test_deep_handler_retains_option_string_across_two_performs(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> Option[string]:
        ...

fn choose() -> Option[string] & {Choice}:
    let first: Option[string] = perform Choice.pick()
    let second: Option[string] = perform Choice.pick()
    return second

fn main() -> None:
    let value: Option[string] = handle choose():
        effect Choice.pick() => resume 'owned'
    let expected: Option[string] = 'owned'
    print(value == expected)
""",
        "true\n",
    )


def test_option_string_clause_propagates_to_outer_handler(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> Option[string]:
        ...

fn choose() -> Option[string] & {Choice}:
    return perform Choice.pick()

fn route(callback: Callable[Option[string]] & {Choice}) -> Option[string] & {Choice}:
    return handle callback():
        effect Choice.pick():
            let outer: Option[string] = perform Choice.pick()
            return resume outer

fn main() -> None:
    let value: Option[string] = handle route(choose):
        effect Choice.pick() => resume 'owned'
    let expected: Option[string] = 'owned'
    print(value == expected)
""",
        "true\n",
    )


def test_option_string_clause_keeps_capture_during_outer_propagation(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> Option[string]:
        ...

fn choose() -> Option[string] & {Choice}:
    return perform Choice.pick()

fn route(callback: Callable[Option[string]] & {Choice}, label: string) -> Option[string] & {Choice}:
    return handle callback():
        effect Choice.pick():
            let outer: Option[string] = perform Choice.pick()
            print(label)
            return resume outer

fn main() -> None:
    let value: Option[string] = handle route(choose, 'capture'):
        effect Choice.pick() => resume 'owned'
    let expected: Option[string] = 'owned'
    print(value == expected)
""",
        "capture\ntrue\n",
    )
