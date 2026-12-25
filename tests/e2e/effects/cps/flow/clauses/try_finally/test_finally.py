"""A handler clause runs due finally work when it finishes."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan


pytestmark = [pytest.mark.e2e, E2E_SKIP]


@pytest.mark.parametrize(
    ("handler", "expected"),
    [("resume true", "hello\ncleanup\n1\n"), ("abort 7", "cleanup\n7\n")],
)
def test_clause_finally_after_effectful_match_guard(tmp_path: Path, handler: str, expected: str) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn guard() -> bool:
        ...
fn choose() -> int32 & {Choice}:
    return perform Choice.first()
fn route(callback: Callable[int32] & {Choice}, items: list[string]) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            try:
                match items:
                    [head, ...tail] if perform Choice.guard() => print(head)
                    _ => print('fallback')
                return resume 1
            finally:
                print('cleanup')
fn main() -> None:
    let items: list[string] = [input()]
    let result: int32 = handle route(choose, items):
        effect Choice.first() => resume 0
        effect Choice.guard() => HANDLER
    print(result)
""".replace("HANDLER", handler),
        expected,
        input_data="hello\n",
    )


def test_clause_finally_runs_after_completed_resume(tmp_path: Path) -> None:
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
            try:
                return resume 1
            finally:
                print('cleanup')
    print(result)
""",
        "cleanup\n11\n",
    )


def test_clause_finally_updates_outer_scalar(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    return perform Choice.pick()

fn main() -> None:
    let seen: int32 = 0
    let result: int32 = handle choose():
        effect Choice.pick():
            try:
                return resume 2
            finally:
                seen := seen + 1
    print(seen)
    print(result)
""",
        "1\n2\n",
    )


def test_clause_finally_updates_outer_managed_value(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    return perform Choice.pick()

fn main() -> None:
    let label: string = input()
    let result: int32 = handle choose():
        effect Choice.pick():
            try:
                return resume 2
            finally:
                label := 'changed'
    print(label)
    print(result)
""",
        "changed\n2\n",
        input_data="original\n",
    )


def test_clause_finally_updates_scalar_after_outer_resume(tmp_path: Path) -> None:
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

fn route(callback: Callable[int32] & {Choice}) -> int32 & {Choice}:
    let seen: int32 = 0
    let result: int32 = handle callback():
        effect Choice.first():
            try:
                return resume 1
            finally:
                seen := seen + 1
    print(seen)
    return result

fn main() -> None:
    let result: int32 = handle route(choose):
        effect Choice.first() => resume 0
        effect Choice.second():
            let first: int32 = resume 2
            let second: int32 = resume 3
            return first + second
    print(result)
""",
        "1\n1\n7\n",
    )


@pytest.mark.parametrize("terminal", ["return 42", "abort 42"])
def test_clause_finally_updates_outer_local_without_resume(tmp_path: Path, terminal: str) -> None:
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

fn route(callback: Callable[int32] & {Choice}) -> int32 & {Choice}:
    let seen: int32 = 0
    let result: int32 = handle callback():
        effect Choice.first():
            try:
                TERMINAL
            finally:
                seen := seen + 1
    print(seen)
    return result

fn main() -> None:
    let result: int32 = handle route(choose):
        effect Choice.first() => resume 0
        effect Choice.second() => resume 2
    print(result)
""".replace("TERMINAL", terminal),
        "1\n42\n",
    )


def test_clause_finally_updates_scalar_across_mixed_operation_arguments(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second(label: string) -> int32:
        ...

fn choose() -> int32 & {Choice}:
    let first: int32 = perform Choice.first()
    let second: int32 = perform Choice.second('owned')
    return first + second

fn route(callback: Callable[int32] & {Choice}) -> int32 & {Choice}:
    let seen: int32 = 0
    let result: int32 = handle callback():
        effect Choice.first():
            try:
                return resume 1
            finally:
                seen := seen + 1
    print(seen)
    return result

fn main() -> None:
    let result: int32 = handle route(choose):
        effect Choice.first() => resume 0
        effect Choice.second(label):
            let first: int32 = resume 2
            let second: int32 = resume 3
            return first + second
    print(result)
""",
        "1\n1\n7\n",
    )


def test_clause_finally_updates_each_branch_after_two_outer_suspensions(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    let first: int32 = perform Choice.first()
    let left: int32 = perform Choice.second()
    let right: int32 = perform Choice.second()
    return first + left + right

fn route(callback: Callable[int32] & {Choice}) -> int32 & {Choice}:
    let seen: int32 = 0
    let result: int32 = handle callback():
        effect Choice.first():
            try:
                return resume 1
            finally:
                seen := seen + 1
    print(seen)
    return result

fn main() -> None:
    let result: int32 = handle route(choose):
        effect Choice.first() => resume 0
        effect Choice.second():
            let first: int32 = resume 2
            let second: int32 = resume 3
            return first + second
    print(result)
""",
        "1\n1\n1\n1\n24\n",
    )


def test_delegated_suspensions_keep_parent_with_different_argument_layouts(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: forwarded operations preserve cleanup frames.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second(label: string) -> int32:
        ...
    fn third() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    let first: int32 = perform Choice.first()
    let left: int32 = perform Choice.second('label')
    let right: int32 = perform Choice.third()
    return first + left + right

fn route(callback: Callable[int32] & {Choice}) -> int32 & {Choice}:
    let seen: int32 = 0
    let result: int32 = handle callback():
        effect Choice.first():
            try:
                return resume 1
            finally:
                seen := seen + 1
    print(seen)
    return result

fn main() -> None:
    let result: int32 = handle route(choose):
        effect Choice.first() => resume 0
        effect Choice.second(label):
            let first: int32 = resume 2
            let second: int32 = resume 3
            return first + second
        effect Choice.third():
            let first: int32 = resume 2
            let second: int32 = resume 3
            return first + second
    print(result)
""",
        "1\n1\n1\n1\n24\n",
    )


def test_clause_finally_precedes_original_computation_cleanup(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: discard follows clause cleanup.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    try:
        return perform Choice.pick()
    finally:
        print('computation')

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick():
            try:
                return 42
            finally:
                print('clause')
    print(result)
""",
        "clause\ncomputation\n42\n",
    )


def test_nested_handlers_keep_distinct_shared_environments_per_clone(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...
    fn third() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    let first: int32 = perform Choice.first()
    let second: int32 = perform Choice.second()
    let third: int32 = perform Choice.third()
    return first + second + third

fn inner(callback: Callable[int32] & {Choice}) -> int32 & {Choice}:
    let inner_seen: int32 = 0
    let result: int32 = handle callback():
        effect Choice.first():
            try:
                return resume 1
            finally:
                inner_seen := inner_seen + 1
    print(inner_seen)
    return result

fn outer(callback: Callable[int32] & {Choice}) -> int32 & {Choice}:
    let outer_seen: int32 = 0
    let result: int32 = handle inner(callback):
        effect Choice.second():
            try:
                return resume 2
            finally:
                outer_seen := outer_seen + 1
    print(outer_seen)
    return result

fn main() -> None:
    let result: int32 = handle outer(choose):
        effect Choice.first() => resume 0
        effect Choice.second() => resume 0
        effect Choice.third():
            let first: int32 = resume 3
            let second: int32 = resume 4
            return first + second
    print(result)
""",
        "1\n1\n1\n1\n13\n",
    )


def test_clause_finally_updates_managed_value_after_outer_resume(tmp_path: Path) -> None:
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

fn route(callback: Callable[int32] & {Choice}, label: string) -> int32 & {Choice}:
    let value: string = label
    let result: int32 = handle callback():
        effect Choice.first():
            try:
                return resume 1
            finally:
                value := 'changed'
    print(value)
    return result

fn main() -> None:
    let label: string = input()
    let result: int32 = handle route(choose, label):
        effect Choice.first() => resume 0
        effect Choice.second():
            let first: int32 = resume 2
            let second: int32 = resume 3
            return first + second
    print(label)
    print(result)
""",
        "changed\nchanged\noriginal\n7\n",
        input_data="original\n",
    )


def test_clause_finally_updates_outer_local_with_managed_handle_result(tmp_path: Path) -> None:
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
    return `value:{first + second}`

fn route(callback: Callable[string] & {Choice}) -> string & {Choice}:
    let seen: int32 = 0
    let result: string = handle callback():
        effect Choice.first():
            try:
                return resume 1
            finally:
                seen := seen + 1
    print(seen)
    return result

fn main() -> None:
    let result: string = handle route(choose):
        effect Choice.first() => resume 0
        effect Choice.second():
            let first: string = resume 2
            let second: string = resume 3
            return first
    print(result)
""",
        "1\n1\nvalue:3\n",
    )


def test_generic_nested_handle_preserves_mutation_and_managed_result(tmp_path: Path) -> None:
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
    return `value:{first + second}`

fn route[T](callback: Callable[T] & {Choice}) -> T & {Choice}:
    let seen: int32 = 0
    let result: T = handle callback():
        effect Choice.first():
            try:
                return resume 1
            finally:
                seen := seen + 1
    print(seen)
    return result

fn main() -> None:
    let result: string = handle route[string](choose):
        effect Choice.first() => resume 0
        effect Choice.second():
            let first: string = resume 2
            let second: string = resume 3
            return first
    print(result)
""",
        "1\n1\nvalue:3\n",
    )


@pytest.mark.parametrize(
    ("outer_clause", "expected"),
    [
        ("effect Choice.second() => abort 9", "1\n9\n"),
        ("effect Choice.second():\n            let branch: int32 = resume 2\n            abort 9", "2\n9\n"),
    ],
)
def test_clause_finally_releases_each_shared_capture_on_abort(tmp_path: Path, outer_clause: str, expected: str) -> None:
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

fn route(callback: Callable[int32] & {Choice}, events: list[int32]) -> int32 & {Choice}:
    let result: int32 = handle callback():
        effect Choice.first():
            try:
                return resume 1
            finally:
                events.append(1)
    return result

fn main() -> None:
    let events: list[int32] = []
    let result: int32 = handle route(choose, events):
        effect Choice.first() => resume 0
        OUTER_CLAUSE
    print(len(events))
    print(result)
""".replace("OUTER_CLAUSE", outer_clause),
        expected,
    )


def test_clause_finally_shadowed_local_does_not_mutate_outer_clone(tmp_path: Path) -> None:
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

fn route(callback: Callable[int32] & {Choice}) -> int32 & {Choice}:
    let seen: int32 = 0
    let result: int32 = handle callback():
        effect Choice.first():
            let seen: int32 = 10
            try:
                return resume 1
            finally:
                seen := seen + 1
                print(seen)
    print(seen)
    return result

fn main() -> None:
    let result: int32 = handle route(choose):
        effect Choice.first() => resume 0
        effect Choice.second():
            let first: int32 = resume 2
            let second: int32 = resume 3
            return first + second
    print(result)
""",
        "11\n0\n11\n0\n11\n7\n",
    )


@pytest.mark.parametrize("expression", ["perform Choice.second()", "read()"])
def test_clause_finally_updates_outer_local_after_clause_performs(tmp_path: Path, expression: str) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    return perform Choice.first()

fn read() -> int32 & {Choice}:
    return perform Choice.second()

fn route(callback: Callable[int32] & {Choice}) -> int32 & {Choice}:
    let seen: int32 = 0
    let result: int32 = handle callback():
        effect Choice.first():
            let selected: int32 = EXPRESSION
            try:
                return resume selected
            finally:
                seen := seen + 1
    print(seen)
    return result

fn main() -> None:
    let result: int32 = handle route(choose):
        effect Choice.first() => resume 0
        effect Choice.second():
            let first: int32 = resume 2
            let second: int32 = resume 3
            return first + second
    print(result)
""".replace("EXPRESSION", expression),
        "1\n1\n5\n",
    )


def test_clause_finally_updates_managed_local_after_clause_performs(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    return perform Choice.first()

fn route(callback: Callable[int32] & {Choice}, initial: string) -> int32 & {Choice}:
    let value: string = initial
    let result: int32 = handle callback():
        effect Choice.first():
            let selected: int32 = perform Choice.second()
            try:
                return resume selected
            finally:
                value := 'changed'
    print(value)
    return result

fn main() -> None:
    let value: string = input()
    let result: int32 = handle route(choose, value):
        effect Choice.first() => resume 0
        effect Choice.second():
            let first: int32 = resume 2
            let second: int32 = resume 3
            return first + second
    print(value)
    print(result)
""",
        "changed\nchanged\noriginal\n5\n",
        input_data="original\n",
    )


@pytest.mark.parametrize(
    "body",
    [
        "seen := seen + 1\n            let selected: int32 = perform Choice.second()",
        "let selected: int32 = perform Choice.second()\n            seen := seen + 1",
    ],
)
def test_clause_updates_outer_local_around_clause_perform(tmp_path: Path, body: str) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    return perform Choice.first()

fn route(callback: Callable[int32] & {Choice}) -> int32 & {Choice}:
    let seen: int32 = 0
    let result: int32 = handle callback():
        effect Choice.first():
            BODY
            return resume selected
    print(seen)
    return result

fn main() -> None:
    let result: int32 = handle route(choose):
        effect Choice.first() => resume 0
        effect Choice.second():
            let first: int32 = resume 2
            let second: int32 = resume 3
            return first + second
    print(result)
""".replace("BODY", body),
        "1\n1\n5\n",
    )


def test_clause_finally_updates_outer_local_after_resumed_branch(tmp_path: Path) -> None:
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

fn route(callback: Callable[int32] & {Choice}) -> int32 & {Choice}:
    let seen: int32 = 0
    let result: int32 = handle callback():
        effect Choice.first():
            let branch: int32 = resume 1
            try:
                return branch
            finally:
                seen := seen + 1
    print(seen)
    return result

fn main() -> None:
    let result: int32 = handle route(choose):
        effect Choice.first() => resume 0
        effect Choice.second():
            let first: int32 = resume 2
            let second: int32 = resume 3
            return first + second
    print(result)
""",
        "1\n1\n7\n",
    )


@pytest.mark.parametrize("loop", ["loop", "for index in 0..1"])
def test_clause_finally_updates_outer_local_after_suspending_loop(tmp_path: Path, loop: str) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    return perform Choice.first()

fn route(callback: Callable[int32] & {Choice}) -> int32 & {Choice}:
    let seen: int32 = 0
    let result: int32 = handle callback():
        effect Choice.first():
            LOOP:
                resume 1
                let selected: int32 = perform Choice.second()
                break
            try:
                return resume 1
            finally:
                seen := seen + 1
    print(seen)
    return result

fn main() -> None:
    let result: int32 = handle route(choose):
        effect Choice.first() => resume 0
        effect Choice.second():
            let first: int32 = resume 2
            let second: int32 = resume 3
            return first + second
    print(result)
""".replace("LOOP", loop),
        "1\n1\n2\n",
    )


@pytest.mark.parametrize("loop", ["loop", "for index in 0..1"])
def test_clause_finally_updates_managed_local_after_suspending_loop(tmp_path: Path, loop: str) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    return perform Choice.first()

fn route(callback: Callable[int32] & {Choice}, initial: string) -> int32 & {Choice}:
    let value: string = initial
    let result: int32 = handle callback():
        effect Choice.first():
            LOOP:
                resume 1
                let selected: int32 = perform Choice.second()
                break
            try:
                return resume 1
            finally:
                value := 'changed'
    print(value)
    return result

fn main() -> None:
    let initial: string = input()
    let result: int32 = handle route(choose, initial):
        effect Choice.first() => resume 0
        effect Choice.second():
            let first: int32 = resume 2
            let second: int32 = resume 3
            return first + second
    print(initial)
    print(result)
""".replace("LOOP", loop),
        "changed\nchanged\noriginal\n2\n",
        input_data="original\n",
    )


@pytest.mark.parametrize(
    ("outer", "expected"),
    [
        ("effect Choice.second() => resume 2", "cleanup\n3\n"),
        (
            "effect Choice.second():\n            let first: int32 = resume 2\n            let second: int32 = resume 3\n            return first + second",
            "cleanup\ncleanup\ncleanup\n7\n",
        ),
    ],
)
def test_clause_finally_runs_after_outer_resume_and_original_discard(tmp_path: Path, outer: str, expected: str) -> None:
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

fn route(callback: Callable[int32] & {Choice}) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            try:
                let branch: int32 = resume 1
                return branch
            finally:
                print('cleanup')

fn main() -> None:
    let result: int32 = handle route(choose):
        effect Choice.first() => resume 99
        OUTER_CLAUSE
    print(result)
""".replace("OUTER_CLAUSE", outer),
        expected,
    )


def test_clause_finally_reads_managed_capture_per_clone(tmp_path: Path) -> None:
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

fn route(callback: Callable[int32] & {Choice}, label: string) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            try:
                let branch: int32 = resume 1
                return branch
            finally:
                print(label)

fn main() -> None:
    let label: string = 'owned'
    let result: int32 = handle route(choose, label):
        effect Choice.first() => resume 99
        effect Choice.second():
            let first: int32 = resume 2
            let second: int32 = resume 3
            return first + second
    print(result)
""",
        "owned\nowned\nowned\n7\n",
    )


def test_nested_clause_finally_runs_inside_out_per_clone(tmp_path: Path) -> None:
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

fn route(callback: Callable[int32] & {Choice}, label: string) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            try:
                try:
                    return resume 1
                finally:
                    print(label)
            finally:
                print('outer')

fn main() -> None:
    let result: int32 = handle route(choose, 'owned'):
        effect Choice.first():
            let last = resume 99
            return last
        effect Choice.second():
            let last = resume 2
            return last
    print(result)
""",
        "owned\nouter\nowned\nouter\n3\n",
    )


def test_clause_finally_releases_owned_local_after_outer_resume(tmp_path: Path) -> None:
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

fn route(callback: Callable[int32] & {Choice}, label: string) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            try:
                return resume 1
            finally:
                let copy: string = label
                print(copy)

fn main() -> None:
    let result: int32 = handle route(choose, 'owned'):
        effect Choice.first() => resume 99
        effect Choice.second() => resume 2
    print(result)
""",
        "owned\n3\n",
    )


def test_clause_finally_captures_condition_without_body_reference(tmp_path: Path) -> None:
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

fn route(callback: Callable[int32] & {Choice}, label: string) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            try:
                return resume 1
            finally:
                if label == 'owned':
                    print('yes')
                else:
                    print('no')

fn main() -> None:
    let result: int32 = handle route(choose, 'owned'):
        effect Choice.first() => resume 99
        effect Choice.second() => resume 2
    print(result)
""",
        "yes\n3\n",
    )


def test_clause_finally_discards_owned_result_from_pure_call(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...

fn make() -> string:
    return 'temporary'

fn choose() -> int32 & {Choice}:
    let first: int32 = perform Choice.first()
    let second: int32 = perform Choice.second()
    return first + second

fn route(callback: Callable[int32] & {Choice}) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            try:
                return resume 1
            finally:
                make()

fn main() -> None:
    let result: int32 = handle route(choose):
        effect Choice.first() => resume 99
        effect Choice.second() => resume 2
    print(result)
""",
        "3\n",
    )


def test_clause_finally_iterates_owned_capture_per_clone(tmp_path: Path) -> None:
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

fn route(callback: Callable[int32] & {Choice}, label: list[string]) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            try:
                return resume 1
            finally:
                for item in label:
                    print(item)

fn main() -> None:
    let label: list[string] = ['owned']
    let result: int32 = handle route(choose, label):
        effect Choice.first():
            let last = resume 99
            return last
        effect Choice.second():
            let last = resume 2
            return last
    print(result)
""",
        "owned\nowned\n3\n",
    )


def test_clause_finally_runs_for_abort_after_completed_branch(tmp_path: Path) -> None:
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

fn route(callback: Callable[int32] & {Choice}, label: string) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            try:
                let completed: int32 = resume 1
                abort 77
            finally:
                print(label)

fn main() -> None:
    let label: string = 'owned'
    let result: int32 = handle route(choose, label):
        effect Choice.first() => resume 99
        effect Choice.second() => resume 2
    print(result)
""",
        "owned\n77\n",
    )


def test_clause_finally_survives_effectful_call_before_resume(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...

fn pick() -> int32 & {Choice}:
    return perform Choice.second()

fn choose() -> int32 & {Choice}:
    return perform Choice.first() + 10

fn route(callback: Callable[int32] & {Choice}, label: string) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            try:
                let picked: int32 = pick()
                return resume picked
            finally:
                print(label)

fn main() -> None:
    let label: string = 'owned'
    let result: int32 = handle route(choose, label):
        effect Choice.first() => resume 0
        effect Choice.second():
            let first: int32 = resume 2
            let second: int32 = resume 3
            return first + second
    print(result)
""",
        "owned\nowned\nowned\n25\n",
    )


def test_managed_clause_finally_keeps_returned_capture_alive(tmp_path: Path) -> None:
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
    return `tag:{first + second}`

fn route(callback: Callable[string] & {Choice}, label: string) -> string & {Choice}:
    return handle callback():
        effect Choice.first():
            try:
                let branch: string = resume 1
                return label
            finally:
                print(label)

fn main() -> None:
    let label: string = 'owned'
    let result: string = handle route(choose, label):
        effect Choice.first() => resume 0
        effect Choice.second() => resume 2
    print(result)
""",
        "owned\nowned\n",
    )


def test_clause_finally_transfers_across_two_outer_suspensions(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...
    fn third() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    let first: int32 = perform Choice.first()
    let second: int32 = perform Choice.second()
    let third: int32 = perform Choice.third()
    return first + second + third

fn route(callback: Callable[int32] & {Choice}, label: string) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            try:
                let branch: int32 = resume 1
                return branch
            finally:
                print(label)

fn main() -> None:
    let label: string = 'owned'
    let result: int32 = handle route(choose, label):
        effect Choice.first() => resume 99
        effect Choice.second() => resume 2
        effect Choice.third():
            print('third')
            return resume 3
    print(result)
""",
        "third\nowned\n6\n",
    )


def test_clause_finally_observes_shared_heap_mutation(tmp_path: Path) -> None:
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
        effect Choice.first():
            try:
                let branch: int32 = resume 1
                return branch
            finally:
                print(len(shared))

fn main() -> None:
    let shared: list[int32] = [1]
    let result: int32 = handle route(choose, shared):
        effect Choice.first() => resume 99
        effect Choice.second():
            shared.append(2)
            return resume 2
    print(result)
    print(len(shared))
""",
        "2\n3\n2\n",
    )


def test_clause_finally_runs_when_handler_discards_without_resume(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    return perform Choice.pick() + 10

fn main() -> None:
    let label: string = 'owned'
    let result: int32 = handle choose():
        effect Choice.pick():
            try:
                return 42
            finally:
                print(label)
    print(result)
""",
        "owned\n42\n",
    )


def test_clause_finally_retains_borrowed_abort_result(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> string:
        ...

fn choose() -> string & {Choice}:
    return perform Choice.pick()

fn main() -> None:
    let label: string = 'owned'
    let result: string = handle choose():
        effect Choice.pick():
            try:
                abort label
            finally:
                print(label)
    print(result)
""",
        "owned\nowned\n",
    )


def test_finally_loop_can_catch_pure_result_per_frame(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> Result[int32, string] & {Choice}:
    try:
        let picked: int32 = perform Choice.pick()
        return Ok(picked)
    finally:
        for index in 0..2:
            try:
                let value: int32 = try Err('failed')
                print(value)
            catch _:
                print(index)

fn main() -> None:
    let result: Result[int32, string] = handle choose():
        effect Choice.pick():
            let last = resume 7
            return last
    match result:
        Ok(value) => print(value)
        _ => print('unexpected')
""",
        "0\n1\n0\n1\n7\n",
    )


@pytest.mark.parametrize(("terminal", "expected"), [("continue", "0\n1\n0\n1\n7\n"), ("break", "0\n0\n7\n")])
def test_finally_loop_catch_exits_each_clone_once(tmp_path: Path, terminal: str, expected: str) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> Result[int32, string] & {Choice}:
    try:
        let picked: int32 = perform Choice.pick()
        return Ok(picked)
    finally:
        for index in 0..2:
            try:
                let value: int32 = try Err('failed')
                print(value)
            catch _:
                print(index)
                TERMINAL

fn main() -> None:
    let result: Result[int32, string] = handle choose():
        effect Choice.pick():
            let last = resume 7
            return last
    match result:
        Ok(value) => print(value)
        _ => print('unexpected')
""".replace("TERMINAL", terminal),
        expected,
    )


@pytest.mark.parametrize(
    ("terminal", "expected"),
    [("continue", "0\ninner\n1\ninner\n7\n"), ("break", "0\ninner\n7\n")],
)
def test_finally_loop_nested_finally_runs_on_exit(tmp_path: Path, terminal: str, expected: str) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    try:
        return perform Choice.pick()
    finally:
        for index in 0..2:
            try:
                print(index)
                TERMINAL
            finally:
                print('inner')

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick() => resume 7
    print(result)
""".replace("TERMINAL", terminal),
        expected,
    )
