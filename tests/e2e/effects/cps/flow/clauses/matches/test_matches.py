"""Match arms can suspend a clause for an outer operation."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan


pytestmark = [pytest.mark.e2e, E2E_SKIP]


def test_clause_match_wraps_optional_resume_value(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> Option[string]:
        ...

fn choose() -> int32 & {Choice}:
    perform Choice.pick()
    return 7

fn main() -> None:
    let label: string = input()
    let result: int32 = handle choose():
        effect Choice.pick():
            match 1:
                1 => resume label
                _ => resume None
            return 9
    print(result)
""",
        "9\n",
        input_data="owned\n",
    )


@pytest.mark.parametrize(
    ("return_type", "expression"),
    [("string", "`value:{label}`"), ("Option[string]", "label"), ("Result[int32, string]", "Err(label)")],
)
def test_clause_match_releases_discarded_pure_result(tmp_path: Path, return_type: str, expression: str) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn decorate(label: string) -> RETURN_TYPE:
    return EXPRESSION

fn choose() -> int32 & {Choice}:
    return perform Choice.pick()

fn main() -> None:
    let label: string = input()
    let result: int32 = handle choose():
        effect Choice.pick():
            match 1:
                1 => decorate(label)
                _ => print('unused')
            return resume 7
    print(result)
""".replace("RETURN_TYPE", return_type).replace("EXPRESSION", expression),
        "7\n",
        input_data="owned\n",
    )


@pytest.mark.parametrize(
    ("return_type", "expression"),
    [("string", "`value:{label}`"), ("Option[string]", "label"), ("Result[int32, string]", "Err(label)")],
)
def test_clause_match_after_outer_perform_releases_discarded_pure_result(
    tmp_path: Path, return_type: str, expression: str
) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...

fn decorate(label: string) -> RETURN_TYPE:
    return EXPRESSION

fn choose() -> int32 & {Choice}:
    return perform Choice.first()

fn route(callback: Callable[int32] & {Choice}, label: string) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            let selected: int32 = perform Choice.second()
            match selected:
                1 => decorate(label)
                _ => print('unused')
            return resume 7

fn main() -> None:
    let label: string = input()
    let result: int32 = handle route(choose, label):
        effect Choice.first() => resume 0
        effect Choice.second() => resume 1
    print(result)
""".replace("RETURN_TYPE", return_type).replace("EXPRESSION", expression),
        "7\n",
        input_data="owned\n",
    )


@pytest.mark.parametrize(("selected", "expected"), [(1, "true\n9\n"), (2, "false\n9\n")])
def test_clause_match_after_outer_perform_wraps_optional_resume_value(
    tmp_path: Path, selected: int, expected: str
) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> Option[string]:
        ...
    fn second() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    let value: Option[string] = perform Choice.first()
    let expected: Option[string] = 'owned'
    print(value == expected)
    return 7

fn route(callback: Callable[int32] & {Choice}, label: string) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            let selected: int32 = perform Choice.second()
            match selected:
                1 => resume label
                _ => resume None
            return 9

fn main() -> None:
    let label: string = input()
    let result: int32 = handle route(choose, label):
        effect Choice.first() => resume None
        effect Choice.second() => resume SELECTED
    print(result)
""".replace("SELECTED", str(selected)),
        expected,
        input_data="owned\n",
    )


@pytest.mark.parametrize(
    ("outer", "expected"),
    [
        ("effect Choice.second() => resume 2", "outer\n11\n"),
        (
            "effect Choice.second():\n            let first: int32 = resume 2\n            let second: int32 = resume 3\n            return first + second",
            "outer\nouter\n22\n",
        ),
    ],
)
def test_clause_match_arm_performs_to_outer_handler(tmp_path: Path, outer: str, expected: str) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    return perform Choice.first() + 10

fn route(callback: Callable[int32] & {Choice}, label: string) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            match 1:
                1 if len(label) > 0 => perform Choice.second()
                _ => print('unused')
            print(label)
            return resume 1

fn main() -> None:
    let label: string = 'outer'
    let result: int32 = handle route(choose, label):
        effect Choice.first() => resume 0
        OUTER_CLAUSE
    print(result)
""".replace("OUTER_CLAUSE", outer),
        expected,
    )


def test_clause_match_releases_discarded_managed_operation(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> string:
        ...

fn choose() -> int32 & {Choice}:
    return perform Choice.first() + 10

fn route(callback: Callable[int32] & {Choice}, label: string) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            match 1:
                1 => perform Choice.second()
                _ => print('unused')
            print(label)
            return resume 1

fn main() -> None:
    let label: string = 'outer'
    let result: int32 = handle route(choose, label):
        effect Choice.first() => resume 0
        effect Choice.second() => resume 'owned'
    print(result)
""",
        "outer\n11\n",
    )


def test_clause_match_subject_performs_to_outer_handler(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    return perform Choice.first() + 10

fn route(callback: Callable[int32] & {Choice}, label: string) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            match perform Choice.second():
                2 => print('selected')
                _ => print('unused')
            print(label)
            return resume 1

fn main() -> None:
    let label: string = 'outer'
    let result: int32 = handle route(choose, label):
        effect Choice.first() => resume 0
        effect Choice.second() => resume 2
    print(result)
""",
        "selected\nouter\n11\n",
    )


@pytest.mark.parametrize(
    ("outer", "expected"),
    [
        ("effect Choice.second() => resume true", "subject\nouter\n11\n"),
        ("effect Choice.second() => resume false", "subject\nfallback\n11\n"),
        (
            "effect Choice.second():\n            let first: int32 = resume true\n            let second: int32 = resume false\n            return first + second",
            "subject\nouter\nfallback\n22\n",
        ),
    ],
)
def test_clause_match_guard_performs_to_outer_handler(tmp_path: Path, outer: str, expected: str) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> bool:
        ...

fn choose() -> int32 & {Choice}:
    return perform Choice.first() + 10

fn subject() -> int32:
    print('subject')
    return 2

fn route(callback: Callable[int32] & {Choice}, label: string) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            match subject():
                2 if perform Choice.second() => print(label)
                _ => print('fallback')
            return resume 1

fn main() -> None:
    let label: string = 'outer'
    let result: int32 = handle route(choose, label):
        effect Choice.first() => resume 0
        OUTER_CLAUSE
    print(result)
""".replace("OUTER_CLAUSE", outer),
        expected,
    )


def test_returned_match_abort_is_terminal(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: abort terminates a returned match arm.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    return perform Choice.pick() + 1

fn main() -> None:
    let number: int32 = 1
    let result: int32 = handle choose():
        effect Choice.pick():
            return match number:
                1 => abort 42
                _ => resume 7
    print(result)
""",
        "42\n",
    )


def test_clause_terminal_exhaustive_match_aborts(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: an exhaustive terminal match needs no trailing return.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    return perform Choice.first()

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.first():
            match 1:
                _ => abort 42
    print(result)
""",
        "42\n",
    )


def test_clause_match_subject_aborts_selected_arm_after_outer_resume(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    return perform Choice.first() + 10

fn route(callback: Callable[int32] & {Choice}) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            match perform Choice.second():
                2 => abort 42
                _ => print('fallback')
            return resume 1

fn main() -> None:
    let result: int32 = handle route(choose):
        effect Choice.first() => resume 0
        effect Choice.second() => resume 2
    print(result)
""",
        "42\n",
    )


def test_clause_match_subject_resumes_selected_arm_after_outer_resume(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    return perform Choice.first() + 10

fn route(callback: Callable[int32] & {Choice}) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            match perform Choice.second():
                2 => resume 1
                _ => abort 42
            return 99

fn main() -> None:
    let result: int32 = handle route(choose):
        effect Choice.first() => resume 0
        effect Choice.second() => resume 2
    print(result)
""",
        "99\n",
    )


@pytest.mark.parametrize("subject", ["label", "'owned'", "`{label}`"])
def test_clause_match_borrowed_string_subject_survives_outer_resume(tmp_path: Path, subject: str) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    return perform Choice.first() + 10

fn route(callback: Callable[int32] & {Choice}, label: string) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            match SUBJECT:
                'owned' => perform Choice.second()
                _ => print('unused')
            print(label)
            return resume 1

fn main() -> None:
    let label: string = 'owned'
    let result: int32 = handle route(choose, label):
        effect Choice.first() => resume 0
        effect Choice.second() => resume 2
    print(result)
""".replace("SUBJECT", subject),
        "owned\n11\n",
    )


def test_clause_match_owned_string_survives_effectful_guard_fallback(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> bool:
        ...

fn choose() -> int32 & {Choice}:
    return perform Choice.first() + 10

fn route(callback: Callable[int32] & {Choice}, label: string) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            match `{label}`:
                'owned' if perform Choice.second() => print('selected')
                _ => print('fallback')
            print(label)
            return resume 1

fn main() -> None:
    let label: string = 'owned'
    let result: int32 = handle route(choose, label):
        effect Choice.first() => resume 0
        effect Choice.second() => resume false
    print(result)
""",
        "fallback\nowned\n11\n",
    )
