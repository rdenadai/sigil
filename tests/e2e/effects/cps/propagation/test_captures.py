"""Captured handler locals must survive forwarding to an outer handler."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan


pytestmark = [pytest.mark.e2e, E2E_SKIP]


def test_clause_perform_widens_signed_operation_argument(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second(value: int64) -> int32:
        ...

fn choose() -> int32 & {Choice}:
    return perform Choice.first()

fn route(callback: Callable[int32] & {Choice}) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            let value: int32 = -1
            let selected: int32 = perform Choice.second(value)
            return resume selected

fn main() -> None:
    let result: int32 = handle route(choose):
        effect Choice.first() => resume 0
        effect Choice.second(argument):
            print(argument)
            return resume 1
    print(result)
""",
        "-1\n1\n",
    )


def test_clause_resume_widens_signed_value_after_outer_perform(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int64:
        ...
    fn second() -> int32:
        ...

fn choose() -> int64 & {Choice}:
    return perform Choice.first()

fn route(callback: Callable[int64] & {Choice}, answer: int32) -> int64 & {Choice}:
    return handle callback():
        effect Choice.first():
            let selected: int32 = perform Choice.second()
            return resume answer

fn main() -> None:
    let fallback: int64 = 0
    let result: int64 = handle route(choose, -1):
        effect Choice.first() => resume fallback
        effect Choice.second() => resume 1
    print(result)
""",
        "-1\n",
    )


def test_clause_perform_wraps_borrowed_optional_argument_per_clone(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second(value: Option[string]) -> int32:
        ...

fn check(value: Option[string]) -> None:
    let expected: Option[string] = 'owned'
    print(value == expected)
    return None

fn choose() -> int32 & {Choice}:
    return perform Choice.first()

fn route(callback: Callable[int32] & {Choice}, label: string) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            let selected: int32 = perform Choice.second(label)
            return resume selected

fn main() -> None:
    let label: string = input()
    let result: int32 = handle route(choose, label):
        effect Choice.first() => resume 0
        effect Choice.second(argument):
            check(argument)
            let first: int32 = resume 1
            let second: int32 = resume 2
            return first + second
    print(label)
    print(result)
""",
        "true\nowned\n3\n",
        input_data="owned\n",
    )


def test_clause_perform_boxes_borrowed_protocol_argument_per_clone(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """protocol Sized:
    value: int32

class Box:
    value: int32 = 42

effect Choice:
    fn first() -> int32:
        ...
    fn second(value: Sized) -> int32:
        ...

fn choose() -> int32 & {Choice}:
    return perform Choice.first()

fn route(callback: Callable[int32] & {Choice}, value: Box) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            let selected: int32 = perform Choice.second(value)
            return resume selected

fn main() -> None:
    let value: Box = Box()
    let result: int32 = handle route(choose, value):
        effect Choice.first() => resume 0
        effect Choice.second(argument):
            print(argument.value)
            let first: int32 = resume 1
            let second: int32 = resume 2
            return first + second
    print(value.value)
    print(result)
""",
        "42\n42\n3\n",
    )


def test_inner_handler_capture_survives_outer_resume(tmp_path: Path) -> None:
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

fn route(callback: Callable[int32] & {Choice}, offset: int32) -> int32 & {Choice}:
    return handle callback():
        effect Choice.second() => resume offset

fn main() -> None:
    let result: int32 = handle route(choose, 4):
        effect Choice.first() => resume 2
        effect Choice.second() => resume 3
    print(result)
""",
        "6\n",
    )


def test_managed_capture_survives_multiple_outer_resumes(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...

fn choose() -> string & {Choice}:
    let first: int32 = perform Choice.first()
    let second: int32 = perform Choice.second()
    return `{first}:{second}`

fn route(callback: Callable[string] & {Choice}, label: string) -> string & {Choice}:
    return handle callback():
        effect Choice.second() => resume int32(len(label))

fn main() -> None:
    let label: string = 'owned'
    let result: string = handle route(choose, label):
        effect Choice.first():
            let first: string = resume 1
            let second: string = resume 2
            return `{first},{second}`
        effect Choice.second() => resume 3
    print(result)
""",
        "1:5,2:5\n",
    )


def test_captured_clause_resume_propagates_to_outer_handler(tmp_path: Path) -> None:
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

fn route(callback: Callable[int32] & {Choice}, offset: int32) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            let first: int32 = resume offset
            return first + offset

fn main() -> None:
    let result: int32 = handle route(choose, 2):
        effect Choice.first() => resume 99
        effect Choice.second() => resume 3
    print(result)
""",
        "7\n",
    )


def test_managed_capture_in_clause_survives_outer_resume(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...

fn choose() -> string & {Choice}:
    let first: int32 = perform Choice.first()
    let second: int32 = perform Choice.second()
    return `{first}:{second}`

fn route(callback: Callable[string] & {Choice}, label: string) -> string & {Choice}:
    return handle callback():
        effect Choice.first():
            let first: string = resume int32(len(label))
            return first

fn main() -> None:
    let label: string = 'owned'
    let result: string = handle route(choose, label):
        effect Choice.first() => resume 99
        effect Choice.second() => resume 3
    print(result)
""",
        "5:3\n",
    )


def test_captured_heap_alias_remains_shared_across_resumes(tmp_path: Path) -> None:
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

fn route(callback: Callable[int32] & {Choice}, shared: list[int32]) -> int32 & {Choice}:
    return handle callback():
        effect Choice.second():
            shared.append(7)
            return resume int32(len(shared))

fn main() -> None:
    let shared: list[int32] = [1]
    let result: int32 = handle route(choose, shared):
        effect Choice.first():
            let first: int32 = resume 1
            let second: int32 = resume 2
            return first + second
        effect Choice.second() => resume 3
    print(result)
    print(int32(len(shared)))
""",
        "8\n3\n",
    )


def test_handler_assignment_updates_captured_local_between_resumes(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    return perform Choice.pick() + 1

fn main() -> None:
    let counter: int32 = 0
    let result: int32 = handle choose():
        effect Choice.pick():
            counter := counter + 1
            let first: int32 = resume counter
            counter := counter + 1
            let second: int32 = resume counter
            return first + second
    print(result)
    print(counter)
""",
        "5\n2\n",
    )


def test_captured_managed_abort_after_outer_resume(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...

fn choose() -> string & {Choice}:
    let first: int32 = perform Choice.first()
    let second: int32 = perform Choice.second()
    return `{first}:{second}`

fn route(callback: Callable[string] & {Choice}, label: string) -> string & {Choice}:
    return handle callback():
        effect Choice.second() => abort label

fn main() -> None:
    let label: string = 'owned'
    let result: string = handle route(choose, label):
        effect Choice.first() => resume 2
        effect Choice.second() => resume 3
    print(result)
""",
        "owned\n",
    )


def test_captured_condition_selects_handler_resume(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    return perform Choice.pick() + 10

fn main() -> None:
    let flag: bool = true
    let result: int32 = handle choose():
        effect Choice.pick():
            if flag:
                return resume 1
            else:
                return resume 2
    print(result)
""",
        "11\n",
    )


def test_captured_nested_handler_keeps_finally_per_clone(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    try:
        let first: int32 = perform Choice.first()
        let second: int32 = perform Choice.second()
        return first + second
    finally:
        print('cleanup')

fn route(callback: Callable[int32] & {Choice}, offset: int32) -> int32 & {Choice}:
    return handle callback():
        effect Choice.second() => resume offset

fn main() -> None:
    let result: int32 = handle route(choose, 4):
        effect Choice.first():
            let first: int32 = resume 1
            let second: int32 = resume 2
            return first + second
        effect Choice.second() => resume 3
    print(result)
""",
        "cleanup\n" * 5 + "11\n",
    )


def test_handler_branch_can_bind_resumed_value(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    return perform Choice.pick() + 10

fn main() -> None:
    let flag: bool = true
    let result: int32 = handle choose():
        effect Choice.pick():
            if flag:
                let branch: int32 = resume 1
                return branch + 2
            else:
                return resume 2
    print(result)
""",
        "13\n",
    )


def test_captured_scalar_mutation_is_isolated_per_outer_resume(tmp_path: Path) -> None:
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

fn route(callback: Callable[int32] & {Choice}, offset: int32) -> int32 & {Choice}:
    return handle callback():
        effect Choice.second():
            offset := offset + 1
            return resume offset

fn main() -> None:
    let result: int32 = handle route(choose, 1):
        effect Choice.first():
            let first: int32 = resume 1
            let second: int32 = resume 2
            return first + second
        effect Choice.second() => resume 99
    print(result)
""",
        "7\n",
    )


def test_captured_else_if_clause_resumes_selected_branch(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    return perform Choice.pick() + 10

fn main() -> None:
    let flag: bool = true
    let result: int32 = handle choose():
        effect Choice.pick():
            if false:
                return resume 1
            else if flag:
                let value: int32 = resume 2
                return value
            else:
                return resume 3
    print(result)
""",
        "12\n",
    )


def test_handler_clause_can_bind_pure_value_before_resume(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    return perform Choice.pick() + 10

fn main() -> None:
    let offset: int32 = 2
    let result: int32 = handle choose():
        effect Choice.pick():
            let selected: int32 = offset + 1
            return resume selected
    print(result)
""",
        "13\n",
    )


def test_handler_branch_can_bind_pure_value_before_resume(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    return perform Choice.pick() + 10

fn main() -> None:
    let offset: int32 = 2
    let flag: bool = true
    let result: int32 = handle choose():
        effect Choice.pick():
            if flag:
                let selected: int32 = offset + 1
                return resume selected
            else:
                return resume 1
    print(result)
""",
        "13\n",
    )


def test_captured_handler_propagates_managed_class_result(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...

class Box:
    value: int32 = 0

    fn new(value: int32):
        self.value := value

fn choose() -> Box & {Choice}:
    let first: int32 = perform Choice.first()
    let second: int32 = perform Choice.second()
    return Box(first + second)

fn route(callback: Callable[Box] & {Choice}, offset: int32) -> Box & {Choice}:
    return handle callback():
        effect Choice.second() => resume offset

fn main() -> None:
    let result: Box = handle route(choose, 4):
        effect Choice.first():
            let first: Box = resume 1
            let second: Box = resume 2
            print(first.value)
            return second
        effect Choice.second() => resume 3
    print(result.value)
""",
        "5\n6\n",
    )


def test_handler_branch_aborts_without_resuming(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    return perform Choice.pick() + 10

fn main() -> None:
    let flag: bool = true
    let result: int32 = handle choose():
        effect Choice.pick():
            if flag:
                abort 42
            else:
                return resume 1
    print(result)
""",
        "42\n",
    )


def test_handler_clause_resumes_after_conditional_fallthrough(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    return perform Choice.pick() + 10

fn main() -> None:
    let flag: bool = false
    let result: int32 = handle choose():
        effect Choice.pick():
            if flag:
                return resume 1
            return resume 2
    print(result)
""",
        "12\n",
    )


def test_handler_clause_checks_pure_assert_before_resuming(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    return perform Choice.pick() + 10

fn main() -> None:
    let limit: int32 = 2
    let result: int32 = handle choose():
        effect Choice.pick():
            assert limit > 0
            return resume limit
    print(result)
""",
        "12\n",
    )


def test_handler_branch_checks_pure_assert_before_resuming(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    return perform Choice.pick() + 10

fn main() -> None:
    let limit: int32 = 2
    let flag: bool = true
    let result: int32 = handle choose():
        effect Choice.pick():
            if flag:
                assert limit > 0
                return resume limit
            else:
                return resume 1
    print(result)
""",
        "12\n",
    )


def test_handler_clause_match_selects_resume(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    return perform Choice.pick() + 10

fn main() -> None:
    let flag: bool = true
    let result: int32 = handle choose():
        effect Choice.pick():
            match flag:
                true => resume 1
                _ => resume 2
            return 42
    print(result)
""",
        "42\n",
    )


def test_handler_clause_match_expression_returns_selected_resume(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    return perform Choice.pick() + 10

fn main() -> None:
    let flag: bool = true
    let result: int32 = handle choose():
        effect Choice.pick():
            return match flag:
                true => resume 1
                _ => resume 2
    print(result)
""",
        "11\n",
    )


def test_handler_clause_match_guard_uses_captured_local(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    return perform Choice.pick() + 10

fn main() -> None:
    let threshold: int32 = 2
    let result: int32 = handle choose():
        effect Choice.pick():
            return match 2:
                2 if threshold > 2 => resume 1
                _ => resume 2
    print(result)
""",
        "12\n",
    )


def test_handler_clause_match_arm_can_abort(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    return perform Choice.pick() + 10

fn main() -> None:
    let flag: bool = true
    let result: int32 = handle choose():
        effect Choice.pick():
            match flag:
                true => abort 42
                _ => resume 1
            return 99
    print(result)
""",
        "42\n",
    )


def test_handler_clause_pure_loop_updates_local_before_resume(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    return perform Choice.pick() + 10

fn main() -> None:
    let total: int32 = handle choose():
        effect Choice.pick():
            let sum: int32 = 0
            for n in 0..3:
                sum := sum + n
            return resume sum
    print(total)
""",
        "13\n",
    )


def test_handler_clause_releases_discarded_pure_string_result(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn label() -> string:
    return `owned`

fn choose() -> int32 & {Choice}:
    return perform Choice.pick() + 10

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick():
            label()
            return resume 1
    print(result)
""",
        "11\n",
    )


def test_managed_handler_branch_selects_resume(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> string:
        ...

fn choose() -> string & {Choice}:
    return perform Choice.pick()

fn main() -> None:
    let flag: bool = true
    let ready: string = 'owned'
    let result: string = handle choose():
        effect Choice.pick():
            if flag:
                return resume ready
            else:
                return resume 'other'
    print(result)
""",
        "owned\n",
    )


def test_managed_handler_branch_retains_borrowed_result(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> string:
        ...

fn choose() -> string & {Choice}:
    return perform Choice.pick()

fn main() -> None:
    let ready: string = 'owned'
    let result: string = handle choose():
        effect Choice.pick():
            if true:
                return ready
            else:
                return resume 'other'
    print(result)
""",
        "owned\n",
    )


def test_class_handler_branch_retains_borrowed_result(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

class Box:
    value: int32 = 0

    fn new(value: int32):
        self.value := value

fn choose() -> Box & {Choice}:
    let picked: int32 = perform Choice.pick()
    return Box(picked)

fn main() -> None:
    let ready: Box = Box(7)
    let result: Box = handle choose():
        effect Choice.pick():
            if true:
                return ready
            else:
                return resume 1
    print(result.value)
""",
        "7\n",
    )


def test_handler_loop_can_resume_multiple_times(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    return perform Choice.pick() + 10

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick():
            for n in 1..3:
                print(n)
                resume n
            return 99
    print(result)
""",
        "1\n2\n99\n",
    )


def test_handler_clause_continues_after_forwarded_bare_resume(tmp_path: Path) -> None:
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

fn route(callback: Callable[int32] & {Choice}, ready: int32) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            resume ready
            return resume ready + 1

fn main() -> None:
    let result: int32 = handle route(choose, 1):
        effect Choice.first() => resume 99
        effect Choice.second() => resume 10
    print(result)
""",
        "12\n",
    )
