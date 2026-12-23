"""Handler clause loops preserve their cursor through outer operations."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan


pytestmark = [pytest.mark.e2e, E2E_SKIP]


@pytest.mark.parametrize("span", ["0..50000", "range(0, 50000)"])
def test_handler_named_range_resume_is_stack_bounded(tmp_path: Path, span: str) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
fn choose() -> int32 & {Choice}:
    return perform Choice.first()
fn route(callback: Callable[int32] & {Choice}) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            let values = SPAN
            for value in values:
                resume 1
            return resume 1
fn main() -> None:
    let result: int32 = handle route(choose):
        effect Choice.first() => resume 0
    print(result)
""".replace("SPAN", span),
        "1\n",
    )


@pytest.mark.parametrize(("active", "count", "expected"), [("false", 50000, "1\n"), ("true", 50000, "1\n")])
def test_handler_resume_loop_with_effectful_call(tmp_path: Path, active: str, count: int, expected: str) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn next() -> int32:
        ...
fn choose() -> int32 & {Choice}:
    return perform Choice.first()
fn next_value(active: bool) -> int32 & {Choice}:
    if active:
        return perform Choice.next()
    return 2
fn route(callback: Callable[int32] & {Choice}) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            for value in 0..COUNT:
                resume 1
                let next = next_value(ACTIVE)
            return resume 1
fn main() -> None:
    let result: int32 = handle route(choose):
        effect Choice.first() => resume 0
        effect Choice.next() => resume 2
    print(result)
""".replace("COUNT", str(count)).replace("ACTIVE", active),
        expected,
    )


@pytest.mark.parametrize(
    "body",
    [
        "resume count\n                count := count + 1",
        "count := count + 1\n                resume count",
    ],
)
def test_long_synchronous_clause_loop_does_not_overflow_stack(tmp_path: Path, body: str) -> None:
    # docs/examples/04-expert/20-effects.sl: synchronous resumes do not grow native stack.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    let first: int32 = perform Choice.first()
    return first + 1

fn route(callback: Callable[int32] & {Choice}) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            let count: int32 = 0
            loop count < 50000:
                LOOP_BODY
            return 9

fn main() -> None:
    let result: int32 = handle route(choose):
        effect Choice.first() => resume 0
        effect Choice.second() => resume 0
    print(result)
""".replace("LOOP_BODY", body),
        "9\n",
    )


@pytest.mark.parametrize(
    "body",
    [
        "resume count\n                note(count)\n                count := count + 1",
        "note(count)\n                resume count\n                count := count + 1",
    ],
)
def test_long_synchronous_clause_loop_with_pure_call_does_not_overflow_stack(tmp_path: Path, body: str) -> None:
    # docs/examples/04-expert/20-effects.sl: a pure call keeps the loop iterative.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...

fn note(value: int32) -> None:
    return

fn choose() -> int32 & {Choice}:
    let first: int32 = perform Choice.first()
    return first + 1

fn route(callback: Callable[int32] & {Choice}) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            let count: int32 = 0
            loop count < 50000:
                LOOP_BODY
            return 9

fn main() -> None:
    let result: int32 = handle route(choose):
        effect Choice.first() => resume 0
        effect Choice.second() => resume 0
    print(result)
""".replace("LOOP_BODY", body),
        "9\n",
    )


def test_long_clause_loop_resumes_in_both_conditional_arms(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: nested synchronous resumes remain stack bounded.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    return perform Choice.first()

fn route(callback: Callable[int32] & {Choice}) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            let count: int32 = 0
            loop count < 50000:
                if count < 25000:
                    resume 1
                else:
                    resume 2
                count := count + 1
            return 9

fn main() -> None:
    let result: int32 = handle route(choose):
        effect Choice.first() => resume 0
    print(result)
""",
        "9\n",
    )


def test_long_clause_loop_with_two_resumes_does_not_overflow_stack(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: multiple synchronous resumes remain stack bounded.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    return perform Choice.first()

fn route(callback: Callable[int32] & {Choice}) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            let count: int32 = 0
            loop count < 50000:
                resume count
                resume count
                count := count + 1
            return 9

fn main() -> None:
    let result: int32 = handle route(choose):
        effect Choice.first() => resume 0
    print(result)
""",
        "9\n",
    )


@pytest.mark.parametrize(
    "bounds", ["0..50000", "0..=49999", "2147483647..=2147483647", "(0 - 2147483647 - 1)..=(0 - 2147483647 - 1)"]
)
def test_long_synchronous_clause_for_does_not_overflow_stack(tmp_path: Path, bounds: str) -> None:
    # docs/examples/04-expert/20-effects.sl: synchronous for-loop resumes are iterative.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    return perform Choice.first()

fn route(callback: Callable[int32] & {Choice}) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            for count in BOUNDS:
                resume count
            return 9

fn main() -> None:
    let result: int32 = handle route(choose):
        effect Choice.first() => resume 0
    print(result)
""".replace("BOUNDS", bounds),
        "9\n",
    )


def test_long_clause_managed_list_reuses_template_storage(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: iterative template storage stays stack bounded.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    return perform Choice.first()

fn observe(text: string) -> None:
    return None

fn route(callback: Callable[int32] & {Choice}, values: list[string]) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            for value in values:
                observe(`item:{value}`)
                resume 0
            return 9

fn main() -> None:
    let values: list[string] = []
    for index in 0..50000:
        values.append('x')
    let result: int32 = handle route(choose, values):
        effect Choice.first() => resume 0
    print(result)
""",
        "9\n",
    )


def test_long_synchronous_clause_managed_list_is_stack_bounded(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: managed loop elements do not grow the stack.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    return perform Choice.first()

fn route(callback: Callable[int32] & {Choice}, values: list[string]) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            for value in values:
                resume int32(len(value))
            return 9

fn main() -> None:
    let values: list[string] = []
    for index in 0..50000:
        values.append('x')
    let result: int32 = handle route(choose, values):
        effect Choice.first() => resume 0
    print(result)
""",
        "9\n",
    )


@pytest.mark.parametrize("body", ["resume value", "resume value\n                resume value"])
def test_long_synchronous_clause_list_loop_does_not_overflow_stack(tmp_path: Path, body: str) -> None:
    # docs/examples/04-expert/20-effects.sl: list-loop resumes do not grow the native stack.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    return perform Choice.first()

fn route(callback: Callable[int32] & {Choice}, values: list[int32]) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            for value in values:
                LOOP_BODY
            return 9

fn main() -> None:
    let values: list[int32] = []
    for index in 0..50000:
        values.append(index)
    let result: int32 = handle route(choose, values):
        effect Choice.first() => resume 0
    print(result)
""".replace("LOOP_BODY", body),
        "9\n",
    )


def test_long_synchronous_clause_string_loop_does_not_overflow_stack(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: string-loop resumes do not grow native stack.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> char:
        ...

fn choose() -> int32 & {Choice}:
    perform Choice.first()
    return 1

fn route(callback: Callable[int32] & {Choice}, text: string) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            for value in text:
                resume value
            return 9

fn main() -> None:
    let text: string = input()
    let result: int32 = handle route(choose, text):
        effect Choice.first() => resume c'a'
    print(result)
""",
        "9\n",
        input_data="x" * 30000 + "\n",
    )


def test_long_synchronous_clause_iterator_loop_does_not_overflow_stack(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: iterator-loop resumes do not grow native stack.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...

fn choose() -> Result[int32, PipelineError] & {Choice}:
    let value: int32 = perform Choice.first()
    return Ok(value)

fn route(callback: Callable[Result[int32, PipelineError]] & {Choice}, cursor: Iterator[int32]) -> Result[int32, PipelineError] & {Choice}:
    return handle callback():
        effect Choice.first():
            for value in cursor:
                resume value
            return Ok(9)

fn main() -> None:
    let values: list[int32] = []
    for index in 0..50000:
        values.append(index)
    let cursor: Iterator[int32] = iter(values)
    let result: Result[int32, PipelineError] = handle route(choose, cursor):
        effect Choice.first() => resume 0
    match result:
        Ok(value) => print(value)
        _ => print('unexpected')
""",
        "9\n",
    )


@pytest.mark.parametrize(
    "outer",
    [
        "print(value)\n            return resume value",
        "print(value)\n            let first: Result[int32, PipelineError] = resume value\n"
        "            let second: Result[int32, PipelineError] = resume value\n"
        "            return second",
    ],
)
def test_iterative_clause_iterator_preserves_suspension(tmp_path: Path, outer: str) -> None:
    # docs/examples/04-expert/20-effects.sl: iterator-loop resumes forward outer operations.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second(value: int32) -> int32:
        ...

fn choose() -> Result[int32, PipelineError] & {Choice}:
    let first: int32 = perform Choice.first()
    let second: int32 = perform Choice.second(first)
    return Ok(second)

fn route(callback: Callable[Result[int32, PipelineError]] & {Choice}, cursor: Iterator[int32]) -> Result[int32, PipelineError] & {Choice}:
    return handle callback():
        effect Choice.first():
            for value in cursor:
                resume value
            return Ok(9)

fn main() -> None:
    let cursor: Iterator[int32] = iter([1, 2])
    let result: Result[int32, PipelineError] = handle route(choose, cursor):
        effect Choice.first() => resume 0
        effect Choice.second(value):
            OUTER
    match result:
        Ok(value) => print(value)
        _ => print('unexpected')
""".replace("OUTER", outer),
        "1\n2\n9\n",
    )


def test_iterative_clause_string_preserves_unicode_suspension(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: string-loop resumes preserve scalar order.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> char:
        ...
    fn second(value: char) -> char:
        ...

fn choose() -> int32 & {Choice}:
    let first: char = perform Choice.first()
    perform Choice.second(first)
    return 1

fn route(callback: Callable[int32] & {Choice}, text: string) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            for index, value in text:
                print(index)
                resume value
            return 9

fn main() -> None:
    let text: string = input()
    let result: int32 = handle route(choose, text):
        effect Choice.first() => resume c'a'
        effect Choice.second(value):
            print(value)
            return resume value
    print(result)
""",
        "0\na\n1\né\n2\n\0\n3\n中\n4\n🙂\n9\n",
        input_data="aé\0中🙂\n",
    )
    ir_text = (tmp_path / "build/program.ll").read_text()
    assert "call i64 @sigil_string_next_scalar" in ir_text
    assert "sigil_string_scalar_at" not in ir_text


def test_iterative_clause_set_preserves_suspension(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: set-loop fast path forwards resumed operations.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second(value: int32) -> int32:
        ...

fn choose() -> int32 & {Choice}:
    let first: int32 = perform Choice.first()
    return perform Choice.second(first)

fn route(callback: Callable[int32] & {Choice}, values: set[int32]) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            for value in values:
                resume value
            return 9

fn main() -> None:
    let values: set[int32] = {7}
    let result: int32 = handle route(choose, values):
        effect Choice.first() => resume 0
        effect Choice.second(value):
            print(value)
            return resume value
    print(result)
""",
        "7\n9\n",
    )


@pytest.mark.parametrize(
    "body",
    [
        "resume count\n                total := total + 1",
        "total := total + 1\n                resume count",
    ],
)
def test_long_clause_for_with_assignments_does_not_overflow_stack(tmp_path: Path, body: str) -> None:
    # docs/examples/04-expert/20-effects.sl: pure assignments surround iterative resumes.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    return perform Choice.first()

fn route(callback: Callable[int32] & {Choice}) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            let total: int32 = 0
            for count in 0..50000:
                LOOP_BODY
            return total

fn main() -> None:
    let result: int32 = handle route(choose):
        effect Choice.first() => resume 0
    print(result)
""".replace("LOOP_BODY", body),
        "50000\n",
    )


def test_long_clause_for_with_two_resumes_does_not_overflow_stack(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: multiple range resumes remain stack bounded.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    return perform Choice.first()

fn route(callback: Callable[int32] & {Choice}) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            for count in 0..50000:
                resume count
                resume count
            return 9

fn main() -> None:
    let result: int32 = handle route(choose):
        effect Choice.first() => resume 0
    print(result)
""",
        "9\n",
    )


@pytest.mark.parametrize("limit", [2, 50000])
def test_long_clause_loop_with_effectful_condition_is_stack_bounded(tmp_path: Path, limit: int) -> None:
    # docs/examples/04-expert/20-effects.sl: handled predicates do not grow the stack per iteration.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn test() -> bool:
        ...

fn choose() -> int32 & {Choice}:
    return perform Choice.first()

fn route(callback: Callable[int32] & {Choice}) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            let count: int32 = 0
            loop perform Choice.test():
                resume count
                count := count + 1
            return count

fn main() -> None:
    let polls: int32 = 0
    let result: int32 = handle route(choose):
        effect Choice.first() => resume 0
        effect Choice.test():
            polls := polls + 1
            return resume polls <= LIMIT
    print(result)
    print(polls)
""".replace("LIMIT", str(limit)),
        f"{limit}\n{limit + 1}\n",
    )


@pytest.mark.parametrize("limit", [2, 50000])
def test_long_clause_loop_with_nonsuspending_effectful_predicate(tmp_path: Path, limit: int) -> None:
    # docs/examples/04-expert/20-effects.sl: immediate predicates do not grow the loop stack.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    return perform Choice.first()

fn keep(count: int32) -> bool & {Choice}:
    return count < LIMIT

fn route(callback: Callable[int32] & {Choice}) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            let count: int32 = 0
            loop keep(count):
                resume count
                count := count + 1
            return count

fn main() -> None:
    let result: int32 = handle route(choose):
        effect Choice.first() => resume 0
    print(result)
""".replace("LIMIT", str(limit)),
        f"{limit}\n",
    )


@pytest.mark.parametrize("limit", [2, 50000])
def test_long_clause_loop_with_suspending_effectful_predicate(tmp_path: Path, limit: int) -> None:
    # docs/examples/04-expert/20-effects.sl: effectful predicate calls forward without growing the stack.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn test() -> bool:
        ...

fn choose() -> int32 & {Choice}:
    return perform Choice.first()

fn keep() -> bool & {Choice}:
    return perform Choice.test()

fn route(callback: Callable[int32] & {Choice}) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            let count: int32 = 0
            loop keep():
                resume count
                count := count + 1
            return count

fn main() -> None:
    let polls: int32 = 0
    let result: int32 = handle route(choose):
        effect Choice.first() => resume 0
        effect Choice.test():
            polls := polls + 1
            return resume polls <= LIMIT
    print(result)
    print(polls)
""".replace("LIMIT", str(limit)),
        f"{limit}\n{limit + 1}\n",
    )


@pytest.mark.parametrize("loop", ["loop count < 50000", "for index in 0..50000"])
@pytest.mark.parametrize(("extra", "expected"), [("", "9\n"), ("print('done')\n                    ", "done\n9\n")])
def test_long_synchronous_clause_loop_with_conditional_break(
    tmp_path: Path, loop: str, extra: str, expected: str
) -> None:
    # docs/examples/04-expert/20-effects.sl: synchronous exits stay stack bounded.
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
    return handle callback():
        effect Choice.first():
            let count: int32 = 0
            LOOP:
                resume count
                if count == 49999:
                    EXTRAbreak
                count := count + 1
            return 9

fn main() -> None:
    let result: int32 = handle route(choose):
        effect Choice.first() => resume 0
        effect Choice.second() => resume 0
    print(result)
""".replace("LOOP", loop).replace("EXTRA", extra),
        expected,
    )
