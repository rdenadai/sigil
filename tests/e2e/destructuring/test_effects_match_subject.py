"""Suspending destructuring match subjects and guards for docs/examples/02-intermediate/18-destructuring.sl."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan

pytestmark = [pytest.mark.e2e, E2E_SKIP]


def test_effectful_match_guard_preserves_list_rest_across_resumes(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> bool:
        ...

fn choose(items: list[string]) -> int32 & {Choice}:
    return match items:
        [head, ...tail] if perform Choice.pick() => int32(len(head)) + int32(len(tail))
        _ => 0

fn main() -> None:
    let items: list[string] = [input(), input()]
    let result: int32 = handle choose(items):
        effect Choice.pick():
            let first = resume true
            let second = resume false
            return first + second
    print(result)
""",
        "6\n",
        input_data="hello\nworld\n",
    )


def test_effectful_match_arm_preserves_list_rest_across_resumes(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose(items: list[string]) -> int32 & {Choice}:
    return match items:
        [head, ...tail] => int32(len(head)) + int32(len(tail)) + perform Choice.pick()
        _ => 0

fn main() -> None:
    let items: list[string] = [input(), input()]
    let result: int32 = handle choose(items):
        effect Choice.pick():
            let first = resume 1
            let second = resume 2
            return first + second
    print(result)
""",
        "15\n",
        input_data="hello\nworld\n",
    )


@pytest.mark.parametrize(
    ("items", "handler", "expected"),
    [
        ("[]", "print(99)\n            return resume 1", "0\n"),
        ("[input(), input()]", "abort 7", "7\n"),
    ],
)
def test_effectful_match_arm_skips_or_aborts_without_leaks(
    tmp_path: Path, items: str, handler: str, expected: str
) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose(items: list[string]) -> int32 & {Choice}:
    return match items:
        [head, ...tail] => int32(len(head)) + int32(len(tail)) + perform Choice.pick()
        _ => 0

fn main() -> None:
    let items: list[string] = ITEMS
    let result: int32 = handle choose(items):
        effect Choice.pick():
            HANDLER
    print(result)
""".replace("ITEMS", items).replace("HANDLER", handler),
        expected,
        input_data="hello\nworld\n",
    )


def test_effectful_match_arm_with_rest_as_intermediate(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose(items: list[string]) -> int32 & {Choice}:
    let count: int32 = match items:
        [head, ...tail] => int32(len(head)) + int32(len(tail)) + perform Choice.pick()
        _ => 0
    return count * 2

fn main() -> None:
    let items: list[string] = [input(), input()]
    let result: int32 = handle choose(items):
        effect Choice.pick():
            let first = resume 1
            let second = resume 2
            return first + second
    print(result)
""",
        "30\n",
        input_data="hello\nworld\n",
    )


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        ("return match SUBJECT:\n        12 => 7\n        _ => 9", "9\n7\n"),
        ("match SUBJECT:\n        12 => print(7)\n        _ => print(9)\n    return 3", "9\n3\n7\n3\n"),
    ],
)
def test_effectful_optional_match_subject_resumes_per_branch(tmp_path: Path, body: str, expected: str) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

class Box:
    pub fn add(self, value: int32) -> int32:
        return value + 10

fn choose(value: Option[Box]) -> int32 & {Choice}:
    BODY

fn main() -> None:
    let result: int32 = handle choose(Box()):
        effect Choice.pick():
            let first: int32 = resume 0
            print(first)
            return resume 2
    print(result)
""".replace("BODY", body).replace("SUBJECT", "value?.add(perform Choice.pick()) ?? 0"),
        expected,
    )


@pytest.mark.parametrize(
    ("handler", "expected"),
    [
        ("let first: int32 = resume 1\n            print(first)\n            return resume 22", "7\n8\n"),
        ("abort 8", "8\n"),
    ],
)
def test_effectful_managed_match_subject_ownership(tmp_path: Path, handler: str, expected: str) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

class Box:
    pub fn label(self, value: int32) -> string:
        return `value:{value}`

fn choose(value: Option[Box]) -> int32 & {Choice}:
    return match value?.label(perform Choice.pick()) ?? 'absent':
        label if len(label) > 0 => int32(len(label))
        _ => 0

fn main() -> None:
    let result: int32 = handle choose(Box()):
        effect Choice.pick():
            HANDLER
    print(result)
""".replace("HANDLER", handler),
        expected,
    )


def test_absent_match_subject_skips_optional_method_effect(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

class Box:
    pub fn add(self, value: int32) -> int32:
        return value + 10

fn choose(value: Option[Box]) -> int32 & {Choice}:
    return match value?.add(perform Choice.pick()) ?? 0:
        0 => 7
        _ => 9

fn main() -> None:
    let result: int32 = handle choose(None):
        effect Choice.pick():
            print(1)
            return resume 2
    print(result)
""",
        "7\n",
    )


def test_effectful_match_subject_in_binding(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

class Box:
    pub fn add(self, value: int32) -> int32:
        return value + 10

fn choose(value: Option[Box]) -> int32 & {Choice}:
    let result: int32 = match value?.add(perform Choice.pick()) ?? 0:
        12 => 7
        _ => 9
    return result

fn main() -> None:
    let result: int32 = handle choose(Box()):
        effect Choice.pick() => resume 2
    print(result)
""",
        "7\n",
    )


def test_effectful_match_subject_and_guard_preserve_order(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

class Box:
    pub fn add(self, value: int32) -> int32:
        return value + 10

fn choose(value: Option[Box]) -> int32 & {Choice}:
    return match value?.add(perform Choice.pick()) ?? 0:
        12 if (value?.add(perform Choice.pick()) ?? 0) > 10 => 7
        _ => 9

fn main() -> None:
    let result: int32 = handle choose(Box()):
        effect Choice.pick():
            print(1)
            return resume 2
    print(result)
""",
        "1\n1\n7\n",
    )


def test_effectful_match_subject_in_assignment(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

class Box:
    pub fn add(self, value: int32) -> int32:
        return value + 10

fn choose(value: Option[Box]) -> int32 & {Choice}:
    let result = 0
    result := match value?.add(perform Choice.pick()) ?? 0:
        12 => 7
        _ => 9
    return result

fn main() -> None:
    let result: int32 = handle choose(Box()):
        effect Choice.pick() => resume 2
    print(result)
""",
        "7\n",
    )


@pytest.mark.parametrize(
    ("handler", "expected"),
    [
        ("let first: int32 = resume 0\n            print(first)\n            return resume 2", "9\n9\n7\n5\n7\n"),
        ("abort 8", "5\n8\n"),
    ],
)
def test_match_subject_assignment_commits_after_resume(tmp_path: Path, handler: str, expected: str) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

class Box:
    pub fn add(self, value: int32) -> int32:
        return value + 10

fn choose(value: Option[Box]) -> int32 & {Choice}:
    let result = 5
    try:
        result := match value?.add(perform Choice.pick()) ?? 0:
            12 => 7
            _ => 9
        return result
    finally:
        print(result)

fn main() -> None:
    let result: int32 = handle choose(Box()):
        effect Choice.pick():
            HANDLER
    print(result)
""".replace("HANDLER", handler),
        expected,
    )


@pytest.mark.parametrize(
    ("handler", "expected"),
    [
        ("let first: string = resume 0\n            print(first)\n            return resume 2", "other\nmatched\n"),
        ("abort 'aborted'", "original\naborted\n"),
    ],
)
def test_match_subject_member_assignment_ownership(tmp_path: Path, handler: str, expected: str) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

class Box:
    value: string = 'original'
    pub fn add(self, value: int32) -> int32:
        return value + 10

fn choose(box: Box, value: Option[Box]) -> string & {Choice}:
    try:
        box.value := match value?.add(perform Choice.pick()) ?? 0:
            12 => `matched`
            _ => `other`
        return box.value
    finally:
        if box.value == 'original':
            print(box.value)

fn main() -> None:
    let result: string = handle choose(Box(), Box()):
        effect Choice.pick():
            HANDLER
    print(result)
""".replace("HANDLER", handler),
        expected,
    )


@pytest.mark.parametrize(
    ("handler", "expected"),
    [
        (
            "let first: int32 = resume 0\n            print(first)\n            return resume 2",
            "prefix 1\n9\nprefix 1\n7\n",
        ),
        ("abort 8", "8\n"),
    ],
)
def test_effectful_match_subject_in_call_argument(tmp_path: Path, handler: str, expected: str) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

class Box:
    pub fn add(self, value: int32) -> int32:
        return value + 10

fn combine(label: string, value: int32) -> int32:
    print(label)
    return value

fn choose(value: Option[Box]) -> int32 & {Choice}:
    return combine(`prefix {1}`, match value?.add(perform Choice.pick()) ?? 0:
        12 => 7
        _ => 9
    )
fn main() -> None:
    let result: int32 = handle choose(Box()):
        effect Choice.pick():
            HANDLER
    print(result)
""".replace("HANDLER", handler),
        expected,
    )


def test_effectful_match_subject_and_guard_in_call_argument(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

class Box:
    pub fn add(self, value: int32) -> int32:
        return value + 10

fn combine(value: int32) -> int32:
    return value

fn choose(value: Option[Box]) -> int32 & {Choice}:
    return combine(match value?.add(perform Choice.pick()) ?? 0:
        12 if (value?.add(perform Choice.pick()) ?? 0) > 10 => 7
        _ => 9
    )

fn main() -> None:
    let result: int32 = handle choose(Box()):
        effect Choice.pick() => resume 2
    print(result)
""",
        "7\n",
    )


@pytest.mark.parametrize(
    ("handler", "expected"),
    [
        (
            "let first: string = resume false\n            print(first)\n            return resume true",
            "fallback 2\nchosen 1\n",
        ),
        ("abort `aborted {3}`", "aborted 3\n"),
    ],
)
def test_effectful_match_binding_with_managed_value_and_fallback(tmp_path: Path, handler: str, expected: str) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> bool:
        ...

fn choose() -> string & {Choice}:
    let label = match 1:
        1 if perform Choice.pick() => `chosen {1}`
        _ => `fallback {2}`
    return label

fn main() -> None:
    let result: string = handle choose():
        effect Choice.pick():
            HANDLER
    print(result)
""".replace("HANDLER", handler),
        expected,
    )


def test_match_guard_inside_spread_preserves_owned_prefix(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> bool:
        ...

fn sum(label: string, first: int32, second: int32) -> int32:
    print(label)
    return first + second

fn choose() -> int32 & {Choice}:
    let pair = (1, match 1:
        1 if perform Choice.pick() => 2
        _ => 3
    )
    let (first, ...rest) = pair
    return sum(`prefix {1}`, first, ...rest)

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick():
            let first: int32 = resume false
            print(first)
            return resume true
    print(result)
""",
        "prefix 1\n4\nprefix 1\n3\n",
    )


def test_effectful_match_arm_in_binding(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...
    fn accept() -> bool:
        ...

fn choose() -> int32 & {Choice}:
    let value = match 1:
        1 if perform Choice.accept() => perform Choice.pick()
        _ => 9
    return value + 1

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick() => resume 2
        effect Choice.accept() => resume true
    print(result)
""",
        "3\n",
    )


def test_intermediate_match_guard_with_perform_on_left_of_comparison(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    let value = match 1:
        1 if perform Choice.pick() > 0 => 7
        _ => 9
    return value

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick() => resume 2
    print(result)
""",
        "7\n",
    )


@pytest.mark.parametrize(
    ("target", "initialization"),
    [("value", "let value = 3"), ("box.value", "let box = Box()")],
)
@pytest.mark.parametrize(("handler", "expected"), [("return resume true", "3\n7\n"), ("abort 8", "3\n8\n")])
def test_effectful_match_guard_assignment_preserves_destination(
    tmp_path: Path, target: str, initialization: str, handler: str, expected: str
) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> bool:
        ...

class Box:
    value: int32 = 3

fn choose() -> int32 & {Choice}:
    INITIALIZATION
    try:
        TARGET := match 1:
            1 if perform Choice.pick() => 7
            _ => 9
        return TARGET
    finally:
        if TARGET == 3:
            print(TARGET)

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick():
            HANDLER
    print(result)
""".replace("INITIALIZATION", initialization)
        .replace("TARGET", target)
        .replace("HANDLER", handler),
        "7\n" if target == "box.value" and handler == "return resume true" else expected,
    )


@pytest.mark.parametrize("binding", [False, True])
@pytest.mark.parametrize(("value", "expected"), [("None", "1\n7\n"), ("5", "5\n")])
def test_coalesce_match_guard_remains_lazy(tmp_path: Path, binding: bool, value: str, expected: str) -> None:
    statement = "let result = " if binding else "return "
    trailing = "    return result\n" if binding else ""
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> bool:
        ...

fn choose(value: Option[int32]) -> int32 & {Choice}:
    STATEMENT value ?? match 1:
        1 if perform Choice.pick() => 7
        _ => 9
TRAILING
fn main() -> None:
    let result: int32 = handle choose(VALUE):
        effect Choice.pick():
            print(1)
            return resume true
    print(result)
""".replace("STATEMENT ", statement)
        .replace("TRAILING", trailing)
        .replace("VALUE", value),
        expected,
    )


def test_destructuring_match_guard_with_coalescing(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> bool:
        ...

fn choose(value: Option[int32]) -> int32 & {Choice}:
    let (first, ...rest) = (1, value ?? match 1:
        1 if perform Choice.pick() => 7
        _ => 9
    )
    let (second,) = rest
    return first + second

fn main() -> None:
    let result: int32 = handle choose(None):
        effect Choice.pick() => resume true
    print(result)
""",
        "8\n",
    )


def test_effectful_match_subject_and_guard_in_assignment(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...
    fn accept() -> bool:
        ...

class Box:
    pub fn add(self, value: int32) -> int32:
        return value + 10

fn choose(value: Option[Box]) -> int32 & {Choice}:
    let result = 0
    result := match value?.add(perform Choice.pick()) ?? 0:
        12 if perform Choice.accept() => 7
        _ => 9
    return result

fn main() -> None:
    let result: int32 = handle choose(Box()):
        effect Choice.pick() => resume 2
        effect Choice.accept() => resume true
    print(result)
""",
        "7\n",
    )


@pytest.mark.parametrize(
    ("setup", "operator"),
    [("", "let"), ("    let label = 'old'\n    let number = 0\n", "")],
)
def test_effectful_match_guard_in_destructuring(tmp_path: Path, setup: str, operator: str) -> None:
    assignment = " = " if operator else " := "
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> bool:
        ...

fn choose() -> int32 & {Choice}:
SETUP    OPERATOR(label, number)ASSIGNMENTmatch 1:
        1 if perform Choice.pick() => (`chosen {1}`, 7)
        _ => (`fallback {2}`, 9)
    print(label)
    return number

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick():
            let first: int32 = resume false
            print(first)
            return resume true
    print(result)
""".replace("SETUP", setup)
        .replace("OPERATOR", f"{operator} " if operator else "")
        .replace("ASSIGNMENT", assignment),
        "fallback 2\n9\nchosen 1\n7\n",
    )


def test_aborted_match_guard_does_not_publish_destructuring(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> bool:
        ...

fn choose() -> int32 & {Choice}:
    let label = `old {1}`
    let number = 3
    try:
        (label, number) := match 1:
            1 if perform Choice.pick() => (`chosen {2}`, 7)
            _ => (`fallback {3}`, 9)
        return number
    finally:
        print(label)
        print(number)

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick():
            abort 8
    print(result)
""",
        "old 1\n3\n8\n",
    )


def test_effectful_match_guard_inside_unary_expression(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> bool:
        ...

fn choose() -> int32 & {Choice}:
    return -(match 1:
        1 if perform Choice.pick() => 7
        _ => 9
    )

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick() => resume true
    print(result)
""",
        "-7\n",
    )


def test_effectful_match_guard_in_list_spread(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> bool:
        ...

fn choose() -> int32 & {Choice}:
    let values = [0, ...match 1:
        1 if perform Choice.pick() => [1, 2]
        _ => [3]
    ]
    return int32(values.len())

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick():
            let first: int32 = resume false
            print(first)
            return resume true
    print(result)
""",
        "2\n3\n",
    )
