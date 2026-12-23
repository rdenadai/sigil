"""Effectful iterator consumption and shared cursor lifetime."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan


pytestmark = [pytest.mark.e2e, E2E_SKIP]


def test_staged_clause_reduce_with_effectful_callback(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: clause callbacks propagate to outer handlers.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn pick(value: int32) -> int32:
        ...
    fn second() -> int32:
        ...

fn add(total: int32, value: int32) -> int32 & {Choice}:
    return total + perform Choice.pick(value)

fn choose() -> int32 & {Choice}:
    return perform Choice.first() + 2

fn route() -> int32 & {Choice}:
    return handle choose():
        effect Choice.first():
            let r: Result[int32, PipelineError] = reduce(range(1, 3), 0, add)
            let x: int32 = resume perform Choice.second()
            return x + 1

fn main() -> None:
    let result: int32 = handle route():
        effect Choice.first() => resume 0
        effect Choice.pick(value) => resume value
        effect Choice.second() => resume 10
    print(result)
""",
        "13\n",
    )


@pytest.mark.parametrize(
    ("expression", "expected"),
    [("show(reduce(range(1, 3), 0, add))", "3\n12\n"), ("1 + show(reduce(range(1, 3), 0, add))", "3\n13\n")],
)
def test_staged_clause_nested_reduce_with_effectful_callback(tmp_path: Path, expression: str, expected: str) -> None:
    # docs/examples/04-expert/20-effects.sl: nested calls preserve callback operations.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn pick(value: int32) -> int32:
        ...
    fn second() -> int32:
        ...

fn add(total: int32, value: int32) -> int32 & {Choice}:
    return total + perform Choice.pick(value)

fn show(result: Result[int32, PipelineError]) -> int32:
    match result:
        Ok(value) => print(value)
        _ => print('unexpected')
    return 0

fn choose() -> int32 & {Choice}:
    return perform Choice.first() + 2

fn route() -> int32 & {Choice}:
    return handle choose():
        effect Choice.first():
            let value: int32 = EXPRESSION
            let resumed: int32 = resume perform Choice.second()
            return value + resumed

fn main() -> None:
    let result: int32 = handle route():
        effect Choice.first() => resume 0
        effect Choice.pick(value) => resume value
        effect Choice.second() => resume 10
    print(result)
""".replace("EXPRESSION", expression),
        expected,
    )


@pytest.mark.parametrize(
    ("effects", "callback", "expected", "input_data"),
    [
        ("", "return total + value", "3\n13\n", None),
        (
            " & {Blocking}",
            "let text: string = input()\n    print(text)\n    return total + value",
            "a\nb\n3\n13\n",
            "a\nb\n",
        ),
    ],
)
def test_staged_clause_reduce_with_synchronous_callback(
    tmp_path: Path, effects: str, callback: str, expected: str, input_data: str | None
) -> None:
    # docs/examples/04-expert/20-effects.sl: synchronous callbacks remain in evaluation order.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...

fn add(total: int32, value: int32) -> int32EFFECTS:
    CALLBACK

fn show(result: Result[int32, PipelineError]) -> int32:
    match result:
        Ok(value) => print(value)
        _ => print('unexpected')
    return 0

fn choose() -> int32 & {Choice}:
    return perform Choice.first() + 2

fn route() -> int32 & {Choice, Blocking}:
    return handle choose():
        effect Choice.first():
            let r: Result[int32, PipelineError] = reduce(range(1, 3), 0, add)
            show(r)
            let x: int32 = resume perform Choice.second()
            return x + 1

fn main() -> None:
    let result: int32 = handle route():
        effect Choice.first() => resume 0
        effect Choice.second() => resume 10
    print(result)
""".replace("CALLBACK", callback).replace("EFFECTS", effects),
        expected,
        input_data=input_data,
    )


def test_staged_clause_reduce_mixed_callback_multishot(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: callback suspension retains the staged clause.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn pick(value: int32) -> int32:
        ...
    fn second() -> int32:
        ...

fn add(total: int32, value: int32) -> int32 & {Choice, Blocking}:
    let text: string = input()
    print(text)
    return total + perform Choice.pick(value)

fn show(result: Result[int32, PipelineError]) -> int32:
    match result:
        Ok(value) => print(value)
        _ => print('unexpected')
    return 0

fn choose() -> int32 & {Choice}:
    return perform Choice.first() + 2

fn route() -> int32 & {Choice, Blocking}:
    return handle choose():
        effect Choice.first():
            let r: Result[int32, PipelineError] = reduce(range(1, 2), 0, add)
            show(r)
            let x: int32 = resume perform Choice.second()
            return x + 1

fn main() -> None:
    let result: int32 = handle route():
        effect Choice.first() => resume 0
        effect Choice.pick(value):
            let left: int32 = resume value
            let right: int32 = resume value + 9
            return left + right
        effect Choice.second() => resume 10
    print(result)
""",
        "once\n1\n10\n26\n",
        input_data="once\n",
    )


def test_staged_clause_each_with_effectful_callback(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: each propagates callback operations from clauses.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn pick(value: int32) -> int32:
        ...
    fn second() -> int32:
        ...

fn observe(value: int32) -> None & {Choice}:
    let picked: int32 = perform Choice.pick(value)
    print(picked)

fn choose() -> int32 & {Choice}:
    return perform Choice.first() + 2

fn route() -> int32 & {Choice}:
    return handle choose():
        effect Choice.first():
            let r: Result[None, PipelineError] = each(range(1, 3), observe)
            let x: int32 = resume perform Choice.second()
            return x + 1

fn main() -> None:
    let result: int32 = handle route():
        effect Choice.first() => resume 0
        effect Choice.pick(value) => resume value
        effect Choice.second() => resume 10
    print(result)
""",
        "1\n2\n13\n",
    )


def test_nested_staged_clause_reduce_with_effectful_callback(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: nested clause bindings retain callback effects.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn pick(value: int32) -> int32:
        ...
    fn second() -> int32:
        ...

fn add(total: int32, value: int32) -> int32 & {Choice}:
    return total + perform Choice.pick(value)

fn choose() -> int32 & {Choice}:
    return perform Choice.first() + 2

fn route() -> int32 & {Choice}:
    return handle choose():
        effect Choice.first():
            if true:
                let r: Result[int32, PipelineError] = reduce(range(1, 3), 0, add)
                let x: int32 = resume perform Choice.second()
                return x + 1
            return 0

fn main() -> None:
    let result: int32 = handle route():
        effect Choice.first() => resume 0
        effect Choice.pick(value) => resume value
        effect Choice.second() => resume 10
    print(result)
""",
        "13\n",
    )


def test_effectful_reduce_callback_resumes_each_item(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: terminal callbacks propagate effects.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick(value: int32) -> int32:
        ...

fn add(total: int32, value: int32) -> int32 & {Choice}:
    return total + perform Choice.pick(value)

fn main() -> None:
    let result: Result[int32, PipelineError] = handle reduce(range(1, 4), 0, add):
        effect Choice.pick(value) => resume value
    match result:
        Ok(value) => print(value)
        _ => print('unexpected')
""",
        "6\n",
    )


def test_effectful_reduce_accepts_inline_lambda(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: callable creation does not suspend.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick(value: int32) -> int32:
        ...

fn main() -> None:
    let result: Result[int32, PipelineError] = handle reduce(range(1, 4), 0, lambda total: int32, value: int32 -> int32 & {Choice} => perform Choice.pick(value) + total):
        effect Choice.pick(value) => resume value
    match result:
        Ok(value) => print(value)
        _ => print('unexpected')
""",
        "6\n",
    )


def test_effectful_reduce_stages_effectful_seed(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: terminal arguments execute before iteration.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn seed() -> int32:
        ...
    fn pick(value: int32) -> int32:
        ...

fn add(total: int32, value: int32) -> int32 & {Choice}:
    return total + perform Choice.pick(value)

fn main() -> None:
    let result: Result[int32, PipelineError] = handle reduce(range(1, 3), perform Choice.seed(), add):
        effect Choice.seed() => resume 10
        effect Choice.pick(value) => resume value
    match result:
        Ok(value) => print(value)
        _ => print('unexpected')
""",
        "13\n",
    )


def test_effectful_reduce_stages_effectful_source(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: source evaluation precedes callbacks.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn source() -> list[int32]:
        ...
    fn pick(value: int32) -> int32:
        ...

fn add(total: int32, value: int32) -> int32 & {Choice}:
    return total + perform Choice.pick(value)

fn main() -> None:
    let result: Result[int32, PipelineError] = handle reduce(perform Choice.source(), 0, add):
        effect Choice.source() => resume [1, 2]
        effect Choice.pick(value) => resume value
    match result:
        Ok(value) => print(value)
        _ => print('unexpected')
""",
        "3\n",
    )


@pytest.mark.parametrize("terminal", ["reduce", "each"])
def test_piped_effectful_terminal_is_handled(tmp_path: Path, terminal: str) -> None:
    # docs/examples/04-expert/20-effects.sl: piped terminals preserve callback effects.
    callback = (
        "fn callback(total: int32, value: int32) -> int32 & {Choice}:\n    return total + perform Choice.pick(value)\n"
        if terminal == "reduce"
        else "fn callback(value: int32) -> None & {Choice}:\n"
        "    let picked: int32 = perform Choice.pick(value)\n"
        "    print(picked)\n"
    )
    expression = "reduce(0, callback)" if terminal == "reduce" else "each(callback)"
    result_type = "int32" if terminal == "reduce" else "None"
    success = "print(value)" if terminal == "reduce" else "print('done')"
    output = "3\n" if terminal == "reduce" else "1\n2\ndone\n"
    run_with_asan(
        tmp_path,
        f"""effect Choice:
    fn pick(value: int32) -> int32:
        ...

{callback}
fn main() -> None:
    let result: Result[{result_type}, PipelineError] = handle range(1, 3) |> {expression}:
        effect Choice.pick(value) => resume value
    match result:
        Ok(value) => {success}
        _ => print('unexpected')
""",
        output,
    )


def test_effectful_function_propagates_piped_reduce(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: piped terminals propagate from function bodies.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick(value: int32) -> int32:
        ...

fn add(total: int32, value: int32) -> int32 & {Choice}:
    return total + perform Choice.pick(value)

fn compute() -> Result[int32, PipelineError] & {Choice}:
    return range(1, 3) |> reduce(0, add)

fn main() -> None:
    let result: Result[int32, PipelineError] = handle compute():
        effect Choice.pick(value) => resume value
    match result:
        Ok(value) => print(value)
        _ => print('unexpected')
""",
        "3\n",
    )


def test_effectful_each_callback_resumes_each_item(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: eager callbacks propagate effects.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick(value: int32) -> int32:
        ...

fn observe(value: int32) -> None & {Choice}:
    let picked: int32 = perform Choice.pick(value)
    print(picked)

fn main() -> None:
    let result: Result[None, PipelineError] = handle each(range(1, 4), observe):
        effect Choice.pick(value) => resume value
    print(result == Ok(None))
""",
        "1\n2\n3\ntrue\n",
    )


def test_effectful_reduce_preserves_managed_accumulator(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: callback state survives suspension.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick(value: int32) -> int32:
        ...

fn add(total: list[int32], value: int32) -> list[int32] & {Choice}:
    let picked: int32 = perform Choice.pick(value)
    total.append(picked)
    return total

fn main() -> None:
    let seed: list[int32] = [0]
    let result: Result[list[int32], PipelineError] = handle reduce(range(1, 4), seed, add):
        effect Choice.pick(value) => resume value
    match result:
        Ok(value) => print(int32(len(value)))
        _ => print('unexpected')
    print(int32(len(seed)))
""",
        "4\n4\n",
    )


def test_effectful_reduce_propagates_through_function(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: terminal effects propagate to callers.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick(value: int32) -> int32:
        ...

fn add(total: int32, value: int32) -> int32 & {Choice}:
    return total + perform Choice.pick(value)

fn calculate() -> Result[int32, PipelineError] & {Choice}:
    return reduce(range(1, 4), 0, add)

fn main() -> None:
    let result: Result[int32, PipelineError] = handle calculate():
        effect Choice.pick(value) => resume value
    match result:
        Ok(value) => print(value)
        _ => print('unexpected')
""",
        "6\n",
    )


def test_effectful_reduce_propagates_through_finally(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: terminal effects compose with cleanup.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick(value: int32) -> int32:
        ...

fn add(total: int32, value: int32) -> int32 & {Choice}:
    return total + perform Choice.pick(value)

fn calculate() -> Result[int32, PipelineError] & {Choice}:
    try:
        return reduce(range(1, 3), 0, add)
    finally:
        print('cleanup')

fn main() -> None:
    let result: Result[int32, PipelineError] = handle calculate():
        effect Choice.pick(value) => resume value
    match result:
        Ok(value) => print(value)
        _ => print('unexpected')
""",
        "cleanup\ncleanup\ncleanup\n3\n",
    )


def test_effectful_reduce_reports_iterator_invalidation(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: terminal errors survive resumption.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick(value: int32) -> int32:
        ...

fn add(total: list[int32], value: int32) -> list[int32] & {Choice}:
    let picked: int32 = perform Choice.pick(value)
    total.append(picked)
    return total

fn main() -> None:
    let values: list[int32] = [1, 2]
    let result: Result[list[int32], PipelineError] = handle reduce(values, values, add):
        effect Choice.pick(value) => resume value
    match result:
        Err(error) => print('invalidated')
        _ => print('unexpected')
    print(int32(len(values)))
""",
        "invalidated\n3\n",
    )


def test_effectful_reduce_multishot_shares_unread_items(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: the first branch consumes the shared cursor.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...

fn add(total: int32, value: int32) -> int32 & {Choice}:
    print(value)
    if value == 1:
        return total + perform Choice.first()
    return total + perform Choice.second()

fn show(result: Result[int32, PipelineError]) -> int32:
    match result:
        Ok(total) => print(total)
        _ => print('unexpected')
    return 0

fn main() -> None:
    let result: Result[int32, PipelineError] = handle reduce(range(1, 3), 0, add):
        effect Choice.first():
            let first: Result[int32, PipelineError] = resume 1
            show(first)
            return resume 10
        effect Choice.second() => resume 2
    match result:
        Ok(total) => print(total)
        _ => print('unexpected')
""",
        "1\n2\n3\n10\n",
    )


def test_effectful_each_multishot_shares_unread_items(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: each resumes share the remaining cursor.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...

fn observe(value: int32) -> None & {Choice}:
    print(value)
    if value == 1:
        perform Choice.first()
    else:
        perform Choice.second()

fn succeeded(result: Result[None, PipelineError]) -> bool:
    return result == Ok(None)

fn main() -> None:
    let result: Result[None, PipelineError] = handle each(range(1, 3), observe):
        effect Choice.first():
            let first: Result[None, PipelineError] = resume 1
            print(succeeded(first))
            return resume 10
        effect Choice.second() => resume 2
    print(succeeded(result))
""",
        "1\n2\ntrue\ntrue\n",
    )


def test_effectful_reduce_multishot_shares_iterator_state(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: heap state remains shared across resumes.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick(value: int32) -> int32:
        ...

fn add(total: int32, value: int32) -> int32 & {Choice}:
    let picked: int32 = perform Choice.pick(value)
    print(picked)
    return total + picked

fn main() -> None:
    let result: Result[int32, PipelineError] = handle reduce(range(1, 2), 0, add):
        effect Choice.pick(value):
            let first: Result[int32, PipelineError] = resume 1
            let second: Result[int32, PipelineError] = resume 10
            return second
    match result:
        Ok(total) => print(total)
        _ => print('unexpected')
""",
        "1\n10\n10\n",
    )


def test_effectful_reduce_abort_releases_iterator_and_accumulator(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: abort discards terminal continuation.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick(value: int32) -> int32:
        ...

fn add(total: list[int32], value: int32) -> list[int32] & {Choice}:
    let picked: int32 = perform Choice.pick(value)
    total.append(picked)
    return total

fn main() -> None:
    let seed: list[int32] = [0]
    let result: Result[list[int32], PipelineError] = handle reduce(range(1, 4), seed, add):
        effect Choice.pick(value) => abort Ok([9])
    match result:
        Ok(values) => print(int32(len(values)))
        _ => print('unexpected')
    print(int32(len(seed)))
""",
        "1\n1\n",
    )


def test_partial_handler_list_loop_continues_after_outer_resume(tmp_path: Path) -> None:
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

fn route(callback: Callable[int32] & {Choice}, values: list[int32]) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            for item in values:
                print(item)
                resume item
            return 99

fn main() -> None:
    let values: list[int32] = [1, 2]
    let result: int32 = handle route(choose, values):
        effect Choice.first() => resume 0
        effect Choice.second() => resume 0
    print(result)
""",
        "1\n2\n99\n",
    )


def test_partial_handler_list_loop_observes_shared_heap_growth(tmp_path: Path) -> None:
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

fn route(callback: Callable[int32] & {Choice}, values: list[int32]) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            for item in values:
                print(item)
                resume item
            return 99

fn main() -> None:
    let values: list[int32] = [1, 2]
    let result: int32 = handle route(choose, values):
        effect Choice.first() => resume 0
        effect Choice.second():
            if int32(len(values)) == 2:
                values.append(3)
                return resume 0
            else:
                return resume 0
    print(result)
""",
        "1\n2\n3\n99\n",
    )


def test_partial_handler_list_loop_preserves_index_after_outer_resume(tmp_path: Path) -> None:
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

fn route(callback: Callable[int32] & {Choice}, values: list[int32]) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            for index, item in values:
                print(index)
                resume item
            return 99

fn main() -> None:
    let values: list[int32] = [1, 2]
    let result: int32 = handle route(choose, values):
        effect Choice.first() => resume 0
        effect Choice.second() => resume 0
    print(result)
""",
        "0\n1\n99\n",
    )


def test_partial_handler_iterator_loop_continues_after_outer_resume(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...

fn choose() -> Result[int32, PipelineError] & {Choice}:
    let first: int32 = perform Choice.first()
    let second: int32 = perform Choice.second()
    return Ok(first + second)

fn route(callback: Callable[Result[int32, PipelineError]] & {Choice}, cursor: Iterator[int32]) -> Result[int32, PipelineError] & {Choice}:
    return handle callback():
        effect Choice.first():
            for item in cursor:
                print(item)
                resume item
            return Ok(99)

fn main() -> Result[None, PipelineError]:
    let cursor: Iterator[int32] = iter([1, 2])
    let result: Result[int32, PipelineError] = handle route(choose, cursor):
        effect Choice.first() => resume 0
        effect Choice.second() => resume 0
    match result:
        Ok(value) => print(value)
        _ => print('error')
    return Ok(None)
""",
        "1\n2\n99\n",
    )


def test_partial_handler_iterator_loop_propagates_mutation_error(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...

fn choose() -> Result[int32, PipelineError] & {Choice}:
    let first: int32 = perform Choice.first()
    let second: int32 = perform Choice.second()
    return Ok(first + second)

fn route(callback: Callable[Result[int32, PipelineError]] & {Choice}, cursor: Iterator[int32]) -> Result[int32, PipelineError] & {Choice}:
    return handle callback():
        effect Choice.first():
            for item in cursor:
                resume item
            return Ok(99)

fn main() -> Result[None, PipelineError]:
    let values: list[int32] = [1, 2]
    let cursor: Iterator[int32] = iter(values)
    values.append(3)
    let result: Result[int32, PipelineError] = handle route(choose, cursor):
        effect Choice.first() => resume 0
        effect Choice.second() => resume 0
    match result:
        Ok(value) => print('unexpected')
        _ => print('source mutated')
    return Ok(None)
""",
        "source mutated\n",
    )


def test_partial_handler_iterator_loop_unwinds_after_outer_mutation(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...

fn choose() -> Result[int32, PipelineError] & {Choice}:
    let first: int32 = perform Choice.first()
    let second: int32 = perform Choice.second()
    return Ok(first + second)

fn route(callback: Callable[Result[int32, PipelineError]] & {Choice}, cursor: Iterator[int32]) -> Result[int32, PipelineError] & {Choice}:
    return handle callback():
        effect Choice.first():
            for item in cursor:
                print(item)
                resume item
            return Ok(99)

fn main() -> Result[None, PipelineError]:
    let values: list[int32] = [1, 2]
    let cursor: Iterator[int32] = iter(values)
    let result: Result[int32, PipelineError] = handle route(choose, cursor):
        effect Choice.first() => resume 0
        effect Choice.second():
            if int32(len(values)) == 2:
                values.append(3)
                return resume 0
            else:
                return resume 0
    match result:
        Ok(value) => print('unexpected')
        _ => print('source mutated')
    return Ok(None)
""",
        "1\nsource mutated\n",
    )


@pytest.mark.parametrize(("values", "expected"), [("[1, 2]", "1\n2\n99\n"), ("[]", "99\n")])
def test_partial_handler_iterates_outer_performed_list(tmp_path: Path, values: str, expected: str) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...
    fn items() -> list[int32]:
        ...

fn choose() -> int32 & {Choice}:
    let first: int32 = perform Choice.first()
    let second: int32 = perform Choice.second()
    return first + second

fn route(callback: Callable[int32] & {Choice}) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            for item in perform Choice.items():
                print(item)
                resume item
            return 99

fn main() -> None:
    let items: list[int32] = VALUES
    let result: int32 = handle route(choose):
        effect Choice.first() => resume 0
        effect Choice.second() => resume 0
        effect Choice.items() => resume items
    print(result)
""".replace("VALUES", values),
        expected,
    )


def test_partial_handler_loop_releases_string_elements_after_resumes(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> string:
        ...
    fn second() -> None:
        ...

fn choose() -> string & {Choice}:
    let first: string = perform Choice.first()
    perform Choice.second()
    return first

fn route(callback: Callable[string] & {Choice}, values: list[string]) -> string & {Choice}:
    return handle callback():
        effect Choice.first():
            for item in values:
                print(item)
                resume item
            return 'done'

fn main() -> None:
    let values: list[string] = ['one', 'two']
    let result: string = handle route(choose, values):
        effect Choice.first() => resume 'fallback'
        effect Choice.second() => resume None
    print(result)
""",
        "one\ntwo\ndone\n",
    )


def test_partial_handler_loop_owns_outer_performed_string_list(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> string:
        ...
    fn second() -> None:
        ...
    fn items() -> list[string]:
        ...

fn choose() -> string & {Choice}:
    let first: string = perform Choice.first()
    perform Choice.second()
    return first

fn route(callback: Callable[string] & {Choice}) -> string & {Choice}:
    return handle callback():
        effect Choice.first():
            for item in perform Choice.items():
                print(item)
                resume item
            return 'done'

fn main() -> None:
    let result: string = handle route(choose):
        effect Choice.first() => resume 'fallback'
        effect Choice.second() => resume None
        effect Choice.items() => resume ['one', 'two']
    print(result)
""",
        "one\ntwo\ndone\n",
    )


@pytest.mark.parametrize(
    ("outer", "expected"),
    [
        ("effect Choice.second() => resume 2", "14\n"),
        (
            "effect Choice.second():\n            let first: int32 = resume 2\n            let second: int32 = resume 3\n            return first + second",
            "29\n",
        ),
    ],
)
def test_clause_managed_local_survives_outer_perform_and_releases(tmp_path: Path, outer: str, expected: str) -> None:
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
            let values: list[int32] = [1, 2]
            let picked: int32 = perform Choice.second()
            return resume int32(len(values)) + picked

fn main() -> None:
    let result: int32 = handle route(choose):
        effect Choice.first() => resume 0
        OUTER_CLAUSE
    print(result)
""".replace("OUTER_CLAUSE", outer),
        expected,
    )


def test_clause_managed_local_survives_outer_perform_and_loop(tmp_path: Path) -> None:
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
            let values: list[int32] = [1, 2]
            let initial: int32 = perform Choice.second()
            for n in values:
                print(n)
                resume n + initial
            return 99

fn main() -> None:
    let result: int32 = handle route(choose):
        effect Choice.first() => resume 0
        effect Choice.second() => resume 3
    print(result)
""",
        "1\n2\n99\n",
    )


@pytest.mark.parametrize("suffix", [False, True])
def test_effectful_iterator_loop_resumes_all_items(tmp_path: Path, suffix: bool) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose(values: list[int32]) -> Result[int32, PipelineError] & {Choice}:
    let total: int32 = 0
    for value in iter(values):
        let picked: int32 = perform Choice.pick()
        total := total + value + picked
    SUFFIX
    return Ok(TOTAL)

fn main() -> Result[None, PipelineError]:
    let values: list[int32] = [1, 2]
    let result: Result[int32, PipelineError] = handle choose(values):
        effect Choice.pick() => resume 2
    match result:
        Ok(value) => print(value)
        _ => print('error')
    print(int32(len(values)))
    return Ok(None)
""".replace("SUFFIX", "let after: int32 = 5" if suffix else "").replace(
            "TOTAL", "total + after" if suffix else "total"
        ),
        "12\n2\n" if suffix else "7\n2\n",
    )


def test_iterator_loop_reassigns_owned_local_before_suspend(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: loop frames own reassigned locals.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose(label: string, values: list[int32]) -> Result[int32, PipelineError] & {Choice}:
    for value in iter(values):
        label := 'changed'
        let picked: int32 = perform Choice.pick()
        print(label)
        break
    return Ok(1)

fn main() -> Result[None, PipelineError]:
    let label: string = input()
    let values: list[int32] = [1]
    let result: Result[int32, PipelineError] = handle choose(label, values):
        effect Choice.pick() => resume 2
    print(label)
    return Ok(None)
""",
        "changed\noriginal\n",
        input_data="original\n",
    )


def test_effectful_iterator_loop_reports_mutated_source(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick(values: list[int32]) -> int32:
        ...

fn mutate(values: list[int32]) -> None:
    values.append(3)
    return None

fn choose(values: list[int32]) -> Result[int32, PipelineError] & {Choice}:
    let total: int32 = 0
    for value in iter(values):
        let picked: int32 = perform Choice.pick(values)
        total := total + value + picked
    return Ok(total)

fn main() -> Result[None, PipelineError]:
    let values: list[int32] = [1, 2]
    let result: Result[int32, PipelineError] = handle choose(values):
        effect Choice.pick(shared):
            mutate(shared)
            return resume 2
    match result:
        Ok(value) => print('unexpected')
        _ => print('source mutated')
    print(int32(len(values)))
    return Ok(None)
""",
        "source mutated\n3\n",
    )


def test_effectful_iterator_parameter_survives_suspension(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose(cursor: Iterator[int32]) -> Result[int32, PipelineError] & {Choice}:
    let total: int32 = 0
    for value in cursor:
        let picked: int32 = perform Choice.pick()
        total := total + value + picked
    return Ok(total)

fn main() -> Result[None, PipelineError]:
    let cursor: Iterator[int32] = iter([1, 2])
    let result: Result[int32, PipelineError] = handle choose(cursor):
        effect Choice.pick() => resume 2
    match result:
        Ok(value) => print(value)
        _ => print('error')
    return Ok(None)
""",
        "7\n",
    )


def test_effectful_iterator_abort_runs_finally_and_releases_cursor(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose(cursor: Iterator[int32]) -> Result[int32, PipelineError] & {Choice}:
    try:
        for value in cursor:
            let picked: int32 = perform Choice.pick()
        return Ok(7)
    finally:
        print('cleanup')

fn main() -> Result[None, PipelineError]:
    let cursor: Iterator[int32] = iter([1, 2])
    let result: Result[int32, PipelineError] = handle choose(cursor):
        effect Choice.pick() => abort Ok(9)
    match result:
        Ok(value) => print(value)
        _ => print('error')
    return Ok(None)
""",
        "cleanup\n9\n",
    )


def test_multishot_iterator_branches_share_cursor_state(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose(cursor: Iterator[int32]) -> Result[int32, PipelineError] & {Choice}:
    let total: int32 = 0
    for value in cursor:
        let picked: int32 = perform Choice.pick()
        total := total + value + picked
    return Ok(total)

fn main() -> Result[None, PipelineError]:
    let cursor: Iterator[int32] = iter([1, 2])
    let result: Result[int32, PipelineError] = handle choose(cursor):
        effect Choice.pick():
            resume 1
            return resume 2
    match result:
        Ok(value) => print(value)
        _ => print('error')
    return Ok(None)
""",
        "3\n",
    )


def test_range_lower_bound_can_suspend_before_iteration(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn start() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    let total: int32 = 0
    for value in (perform Choice.start())..3:
        total := total + value
    return total

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.start() => resume 1
    print(result)
""",
        "3\n",
    )


def test_range_pure_lower_bound_runs_once_before_multishot_upper_bound(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn stop() -> int32:
        ...

fn prefix() -> int32:
    print('prefix')
    return 1

fn choose() -> int32 & {Choice}:
    let total: int32 = 0
    for value in prefix()..perform Choice.stop():
        total := total + value
    return total

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.stop():
            let first: int32 = resume 3
            let second: int32 = resume 4
            return first + second
    print(result)
""",
        "prefix\n9\n",
    )
