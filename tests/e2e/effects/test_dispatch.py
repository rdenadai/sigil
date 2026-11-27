"""Ownership across effectful Callable dispatch."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan as _run_with_asan


pytestmark = [pytest.mark.e2e, E2E_SKIP]


@pytest.mark.parametrize(
    ("choice", "expected", "assigned"),
    [
        ("first\n", "alpha:2\n", "beta"),
        ("second\n", "beta:2\n", "beta"),
        ("first\n", "alpha:2\n", "beta_alias"),
        ("second\n", "beta:2\n", "beta_alias"),
        ("first\n", "alpha:2\n", "beta_alias_chain"),
        ("second\n", "beta:2\n", "beta_alias_chain"),
        ("first\n", "alpha:2\n", "mutable_alias"),
        ("second\n", "beta:2\n", "mutable_alias"),
    ],
)
def test_mutable_effectful_callable_transfers_managed_result(
    tmp_path: Path, choice: str, expected: str, assigned: str
) -> None:
    _run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn alpha() -> string & {Choice}:
    let prefix: string = 'alpha'
    let picked: int32 = perform Choice.pick()
    return `{prefix}:{picked}`

fn beta() -> string & {Choice}:
    let prefix: string = 'beta'
    let picked: int32 = perform Choice.pick()
    return `{prefix}:{picked}`

fn main() -> None:
    const beta_alias: Callable[string] & {Choice} = beta
    const beta_alias_chain: Callable[string] & {Choice} = beta_alias
    let mutable_alias: Callable[string] & {Choice} = beta
    let operation: Callable[string] & {Choice} = alpha
    if input() == 'second':
        operation := ASSIGNED_TARGET
    let value: string = handle operation():
        effect Choice.pick() => resume 2
    print(value)
""".replace("ASSIGNED_TARGET", assigned),
        expected,
        input_data=choice,
    )


@pytest.mark.parametrize(("choice", "expected"), [("first\n", "alpha:2\n"), ("second\n", "beta:2\n")])
def test_mutable_alias_dispatches_multiple_known_targets(tmp_path: Path, choice: str, expected: str) -> None:
    _run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn alpha() -> string & {Choice}:
    let prefix: string = 'alpha'
    let picked: int32 = perform Choice.pick()
    return `{prefix}:{picked}`

fn beta() -> string & {Choice}:
    let prefix: string = 'beta'
    let picked: int32 = perform Choice.pick()
    return `{prefix}:{picked}`

fn main() -> None:
    let candidate: Callable[string] & {Choice} = alpha
    if input() == 'second':
        candidate := beta
    let operation: Callable[string] & {Choice} = alpha
    operation := candidate
    let value: string = handle operation():
        effect Choice.pick() => resume 2
    print(value)
""",
        expected,
        input_data=choice,
    )


@pytest.mark.parametrize(("choice", "expected"), [("first\n", "owned:2\n"), ("second\n", "owned:beta:2\n")])
def test_mutable_alias_forwards_managed_argument_through_callback(tmp_path: Path, choice: str, expected: str) -> None:
    _run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn alpha(label: string) -> string & {Choice}:
    let picked: int32 = perform Choice.pick()
    return `{label}:{picked}`

fn beta(label: string) -> string & {Choice}:
    let picked: int32 = perform Choice.pick()
    return `{label}:beta:{picked}`

fn apply(callback: Callable[string, string] & {Choice}, label: string) -> string & {Choice}:
    return callback(label)

fn main() -> None:
    let alias: Callable[string, string] & {Choice} = alpha
    let operation: Callable[string, string] & {Choice} = alpha
    if input() == 'second':
        alias := beta
    operation := alias
    let label: string = 'owned'
    let result: string = handle apply(operation, label):
        effect Choice.pick() => resume 2
    print(result)
""",
        expected,
        input_data=choice,
    )


@pytest.mark.parametrize(("choice", "expected"), [("first\n", "1\n1\n"), ("second\n", "2\n2\n")])
def test_mutable_callable_dispatch_returns_owned_list(tmp_path: Path, choice: str, expected: str) -> None:
    _run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> list[int32]:
        ...

fn alpha() -> list[int32] & {Choice}:
    let value: list[int32] = perform Choice.pick()
    return value

fn beta() -> list[int32] & {Choice}:
    let value: list[int32] = perform Choice.pick()
    value.append(3)
    return value

fn main() -> None:
    let operation: Callable[list[int32]] & {Choice} = alpha
    if input() == 'second':
        operation := beta
    let shared: list[int32] = [1]
    let result: list[int32] = handle operation():
        effect Choice.pick() => resume shared
    print(len(result))
    print(len(shared))
""",
        expected,
        input_data=choice,
    )


@pytest.mark.parametrize(("choice", "expected"), [("first\n", "6\n"), ("second\n", "8\n")])
def test_mutable_callable_dispatch_returns_float64(tmp_path: Path, choice: str, expected: str) -> None:
    _run_with_asan(
        tmp_path,
        """effect Measure:
    fn sample() -> float64:
        ...

fn alpha() -> float64 & {Measure}:
    return perform Measure.sample() + float64(1.0)

fn beta() -> float64 & {Measure}:
    return perform Measure.sample() + float64(2.0)

fn main() -> None:
    let operation: Callable[float64] & {Measure} = alpha
    if input() == 'second':
        operation := beta
    let result: float64 = handle operation():
        effect Measure.sample() => resume float64(2.0)
    print(int32(result * float64(2.0)))
""",
        expected,
        input_data=choice,
    )


@pytest.mark.parametrize(
    ("choice", "expected", "invoke"),
    [
        ("choose\n", "12\n", "operation()"),
        ("other\n", "22\n", "operation()"),
        ("choose\n", "17\n", "apply_plus(operation)"),
        ("other\n", "27\n", "apply_plus(operation)"),
    ],
)
def test_mutable_callable_dispatches_noncapturing_effectful_lambda(
    tmp_path: Path, choice: str, expected: str, invoke: str
) -> None:
    _run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    return perform Choice.pick() + 10

fn other() -> int32 & {Choice}:
    return perform Choice.pick() + 20

fn apply_plus(callback: Callable[int32] & {Choice}) -> int32 & {Choice}:
    return callback() + 5

fn main() -> None:
    let operation: Callable[int32] & {Choice} = choose
    let alias: Callable[int32] & {Choice} = lambda -> int32 & {Choice} => other()
    if input() == 'other':
        operation := alias
    let result: int32 = handle INVOKE:
        effect Choice.pick() => resume 2
    print(result)
""".replace("INVOKE", invoke),
        expected,
        input_data=choice,
    )


def test_capturing_effectful_lambda_uses_creation_time_value(tmp_path: Path) -> None:
    _run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose(amount: int32) -> int32 & {Choice}:
    return perform Choice.pick() + amount

fn main() -> None:
    let delta: int32 = 5
    let operation: Callable[int32] & {Choice} = lambda -> int32 & {Choice} => choose(delta)
    delta := 10
    let result: int32 = handle operation():
        effect Choice.pick():
            let first: int32 = resume 1
            let second: int32 = resume 2
            print(first)
            print(second)
            return first + second
    print(result)
""",
        "6\n7\n13\n",
    )


@pytest.mark.parametrize("invoke", ["operation()", "apply(operation)"])
def test_capturing_effectful_lambda_retains_string_snapshot(tmp_path: Path, invoke: str) -> None:
    _run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose(label: string) -> string & {Choice}:
    let picked: int32 = perform Choice.pick()
    return `{label}:{picked}`

fn apply(callback: Callable[string] & {Choice}) -> string & {Choice}:
    return callback()

fn main() -> None:
    let label: string = 'owned'
    let operation: Callable[string] & {Choice} = lambda -> string & {Choice} => choose(label)
    label := 'changed'
    let done: string = handle INVOKE:
        effect Choice.pick():
            let first: string = resume 1
            let second: string = resume 2
            print(first)
            print(second)
            return first
    print(done)
    print(label)
""".replace("INVOKE", invoke),
        "owned:1\nowned:2\nowned:1\nchanged\n",
    )


def test_capturing_effectful_lambda_suffix_reads_creation_time_value(tmp_path: Path) -> None:
    _run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose(amount: int32) -> int32 & {Choice}:
    return perform Choice.pick() + amount

fn main() -> None:
    let delta: int32 = 5
    let operation: Callable[int32] & {Choice} = lambda -> int32 & {Choice} => choose(delta) + delta
    delta := 10
    let result: int32 = handle operation():
        effect Choice.pick():
            let first: int32 = resume 1
            let second: int32 = resume 2
            print(first)
            print(second)
            return first + second
    print(result)
""",
        "11\n12\n23\n",
    )


def test_capturing_effectful_lambda_forwards_two_snapshot_arguments(tmp_path: Path) -> None:
    _run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose(left: int32, right: int32) -> int32 & {Choice}:
    return perform Choice.pick() + left + right

fn main() -> None:
    let left: int32 = 5
    let right: int32 = 7
    let operation: Callable[int32] & {Choice} = lambda -> int32 & {Choice} => choose(left, right)
    left := 10
    right := 20
    let result: int32 = handle operation():
        effect Choice.pick():
            let first: int32 = resume 1
            let second: int32 = resume 2
            print(first)
            print(second)
            return first + second
    print(result)
""",
        "13\n14\n27\n",
    )


@pytest.mark.parametrize("binding", ["let", "const"])
def test_capturing_lambda_performs_with_creation_time_value(tmp_path: Path, binding: str) -> None:
    _run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn main() -> None:
    let delta: int32 = 5
    BINDING operation: Callable[int32] & {Choice} = lambda -> int32 & {Choice} => perform Choice.pick() + delta
    delta := 10
    let result: int32 = handle operation():
        effect Choice.pick():
            let first: int32 = resume 1
            let second: int32 = resume 2
            print(first)
            print(second)
            return first + second
    print(result)
""".replace("BINDING", binding),
        "6\n7\n13\n",
    )


@pytest.mark.parametrize(
    ("argument", "expected"),
    [
        ("label", "owned\nowned\nowned\nchanged\n"),
        ("'literal'", "literal\nliteral\nliteral\nchanged\n"),
    ],
)
def test_lambda_performs_with_managed_operation_argument(tmp_path: Path, argument: str, expected: str) -> None:
    _run_with_asan(
        tmp_path,
        """effect Choice:
    fn read(prompt: string) -> string:
        ...

fn main() -> None:
    let label: string = 'owned'
    let operation: Callable[string] & {Choice} = lambda -> string & {Choice} => perform Choice.read(ARGUMENT)
    label := 'changed'
    let done: string = handle operation():
        effect Choice.read(prompt):
            let first: string = resume prompt
            let second: string = resume prompt
            print(first)
            print(second)
            return first
    print(done)
    print(label)
""".replace("ARGUMENT", argument),
        expected,
    )


@pytest.mark.parametrize("invoke", ["operation(value)", "apply(operation, value)"])
def test_parameterized_lambda_performs_with_its_argument(tmp_path: Path, invoke: str) -> None:
    _run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick(value: int32) -> int32:
        ...

fn apply(callback: Callable[int32, int32] & {Choice}, value: int32) -> int32 & {Choice}:
    return callback(value)

fn main() -> None:
    let operation: Callable[int32, int32] & {Choice} = lambda amount: int32 -> int32 & {Choice} => perform Choice.pick(amount)
    let value: int32 = 5
    let result: int32 = handle INVOKE:
        effect Choice.pick(selected) => resume selected + 1
    print(result)
""".replace("INVOKE", invoke),
        "6\n",
    )


def test_parameterized_lambda_preserves_borrowed_string_argument(tmp_path: Path) -> None:
    _run_with_asan(
        tmp_path,
        """effect Choice:
    fn read(prompt: string) -> string:
        ...

fn main() -> None:
    let text: string = 'owned'
    let operation: Callable[string, string] & {Choice} = lambda prompt: string -> string & {Choice} => perform Choice.read(prompt)
    let result: string = handle operation(text):
        effect Choice.read(prompt) => resume prompt
    print(result)
    print(text)
""",
        "owned\nowned\n",
    )


def test_parameterized_lambda_resumes_into_its_return_suffix(tmp_path: Path) -> None:
    _run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn main() -> None:
    let operation: Callable[int32, int32] & {Choice} = lambda amount: int32 -> int32 & {Choice} => perform Choice.pick() + amount
    let result: int32 = handle operation(5):
        effect Choice.pick() => resume 2
    print(result)
""",
        "7\n",
    )


@pytest.mark.parametrize("binding", ["let", "const"])
def test_returned_effectful_closure_preserves_captured_string(tmp_path: Path, binding: str) -> None:
    _run_with_asan(
        tmp_path,
        """effect Choice:
    fn read(prompt: string) -> string:
        ...

fn make(label: string) -> (Callable[string] & {Choice}):
    return lambda -> string & {Choice} => perform Choice.read(label)

fn main() -> None:
    let label: string = 'owned'
    BINDING operation: Callable[string] & {Choice} = make(label)
    label := 'changed'
    let result: string = handle operation():
        effect Choice.read(prompt):
            let first: string = resume prompt
            let second: string = resume prompt
            print(first)
            print(second)
            return first
    print(result)
    print(label)
""".replace("BINDING", binding),
        "owned\nowned\nowned\nchanged\n",
    )


@pytest.mark.parametrize(("choice", "expected"), [("first\n", "owned\n"), ("second\n", "other\n")])
def test_factory_selects_effectful_closure(tmp_path: Path, choice: str, expected: str) -> None:
    _run_with_asan(
        tmp_path,
        """effect Choice:
    fn read(prompt: string) -> string:
        ...

fn select(flag: bool, label: string) -> (Callable[string] & {Choice}):
    if flag:
        return lambda -> string & {Choice} => perform Choice.read(label)
    else:
        return lambda -> string & {Choice} => perform Choice.read('other')

fn main() -> None:
    let flag: bool = true
    if input() == 'second':
        flag := false
    let operation: Callable[string] & {Choice} = select(flag, 'owned')
    let result: string = handle operation():
        effect Choice.read(prompt) => resume prompt
    print(result)
""",
        expected,
        input_data=choice,
    )


@pytest.mark.parametrize(("choice", "expected"), [("alpha\n", "alpha\n"), ("beta\n", "beta\n")])
def test_reassigned_factory_closure_uses_its_own_environment(tmp_path: Path, choice: str, expected: str) -> None:
    _run_with_asan(
        tmp_path,
        """effect Choice:
    fn read(prompt: string) -> string:
        ...

fn make(label: string) -> (Callable[string] & {Choice}):
    return lambda -> string & {Choice} => perform Choice.read(label)

fn main() -> None:
    let operation: Callable[string] & {Choice} = make('alpha')
    if input() == 'beta':
        operation := make('beta')
    let result: string = handle operation():
        effect Choice.read(prompt) => resume prompt
    print(result)
""",
        expected,
        input_data=choice,
    )


@pytest.mark.parametrize(("choice", "expected"), [("choose\n", "7\n"), ("other\n", "1\n")])
def test_mutable_dispatch_propagates_nested_abort_only_from_selected_branch(
    tmp_path: Path, choice: str, expected: str
) -> None:
    _run_with_asan(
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

fn other() -> int32 & {Choice}:
    return perform Choice.first()

fn main() -> None:
    let operation: Callable[int32] & {Choice} = choose
    if input() == 'other':
        operation := other
    let result: int32 = handle operation():
        effect Choice.first() => resume 1
        effect Choice.second() => abort 7
    print(result)
""",
        expected,
        input_data=choice,
    )


@pytest.mark.parametrize(("choice", "expected"), [("first\n", "12\n"), ("second\n", "22\n")])
@pytest.mark.parametrize(
    "body", ["return callback", "let alias: Callable[int32] & {Choice} = callback\n    return alias"]
)
def test_pure_factory_forwards_effectful_callable_argument(
    tmp_path: Path, choice: str, expected: str, body: str
) -> None:
    _run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn first() -> int32 & {Choice}:
    return perform Choice.pick() + 10

fn second() -> int32 & {Choice}:
    return perform Choice.pick() + 20

fn pass_through(callback: Callable[int32] & {Choice}) -> (Callable[int32] & {Choice}):
    FACTORY_BODY

fn main() -> None:
    let callback: Callable[int32] & {Choice} = first
    if input() == 'second':
        callback := second
    let operation: Callable[int32] & {Choice} = pass_through(callback)
    let value: int32 = handle operation():
        effect Choice.pick() => resume 2
    print(value)
""".replace("FACTORY_BODY", body),
        expected,
        input_data=choice,
    )


def test_pure_factory_returns_captured_lambda_through_local_aliases(tmp_path: Path) -> None:
    _run_with_asan(
        tmp_path,
        """effect Choice:
    fn read(prompt: string) -> string:
        ...

fn make(label: string) -> (Callable[string] & {Choice}):
    let callback: Callable[string] & {Choice} = lambda -> string & {Choice} => perform Choice.read(label)
    const alias: Callable[string] & {Choice} = callback
    return alias

fn main() -> None:
    const operation: Callable[string] & {Choice} = make('owned')
    let result: string = handle operation():
        effect Choice.read(prompt):
            let first: string = resume prompt
            let second: string = resume prompt
            print(first)
            print(second)
            return first
    print(result)
""",
        "owned\nowned\nowned\n",
    )


@pytest.mark.parametrize(("choice", "expected"), [("ready\n", "42\n"), ("suspended\n", "2\n")])
def test_effectful_callable_may_finish_without_suspending(tmp_path: Path, choice: str, expected: str) -> None:
    _run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn ready() -> int32 & {Choice}:
    return 42

fn suspended() -> int32 & {Choice}:
    return perform Choice.pick()

fn main() -> None:
    let operation: Callable[int32] & {Choice} = ready
    if input() == 'suspended':
        operation := suspended
    let result: int32 = handle operation():
        effect Choice.pick() => resume 2
    print(result)
""",
        expected,
        input_data=choice,
    )


def test_effectful_lambda_may_finish_without_suspending(tmp_path: Path) -> None:
    _run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn main() -> None:
    let operation: Callable[int32] & {Choice} = lambda -> int32 & {Choice} => 42
    let result: int32 = handle operation():
        effect Choice.pick() => resume 2
    print(result)
""",
        "42\n",
    )


def test_effectful_callable_with_unknown_factory_alias_suspends(tmp_path: Path) -> None:
    _run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    return perform Choice.pick() + 10

fn factory(callback: Callable[int32] & {Choice}) -> (Callable[int32] & {Choice}):
    let alias: Callable[int32] & {Choice} = callback
    alias := choose
    return alias

fn main() -> None:
    let operation: Callable[int32] & {Choice} = factory(choose)
    let result: int32 = handle operation():
        effect Choice.pick() => resume 2
    print(result)
""",
        "12\n",
    )


def test_dynamic_callable_resumes_same_frame_twice(tmp_path: Path) -> None:
    _run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    return perform Choice.pick() + 10

fn factory(callback: Callable[int32] & {Choice}) -> (Callable[int32] & {Choice}):
    let alias: Callable[int32] & {Choice} = callback
    alias := choose
    return alias

fn main() -> None:
    let operation: Callable[int32] & {Choice} = factory(choose)
    let result: int32 = handle operation():
        effect Choice.pick():
            let first: int32 = resume 1
            let second: int32 = resume 2
            return first + second
    print(result)
""",
        "23\n",
    )


def test_dynamic_callable_aborts_after_completed_resume(tmp_path: Path) -> None:
    _run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    return perform Choice.pick() + 10

fn factory(callback: Callable[int32] & {Choice}) -> (Callable[int32] & {Choice}):
    let alias: Callable[int32] & {Choice} = callback
    alias := choose
    return alias

fn main() -> None:
    let operation: Callable[int32] & {Choice} = factory(choose)
    let result: int32 = handle operation():
        effect Choice.pick():
            let completed: int32 = resume 1
            print(completed)
            abort 7
    print(result)
""",
        "11\n7\n",
    )


def test_dynamic_callable_suspends_again_after_resume(tmp_path: Path) -> None:
    _run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    let first: int32 = perform Choice.pick()
    let second: int32 = perform Choice.pick()
    return first + second

fn factory(callback: Callable[int32] & {Choice}) -> (Callable[int32] & {Choice}):
    let alias: Callable[int32] & {Choice} = callback
    alias := choose
    return alias

fn main() -> None:
    let operation: Callable[int32] & {Choice} = factory(choose)
    let result: int32 = handle operation():
        effect Choice.pick() => resume 2
    print(result)
""",
        "4\n",
    )


@pytest.mark.parametrize(("answer", "expected"), [("choose", "18\n"), ("other", "22\n")])
def test_mutable_callable_can_dispatch_to_capturing_lambda(tmp_path: Path, answer: str, expected: str) -> None:
    _run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    return perform Choice.pick() + 10

fn other() -> int32 & {Choice}:
    return perform Choice.pick() + 20

fn main() -> None:
    let delta: int32 = 3
    let operation: Callable[int32] & {Choice} = other
    if input() == 'choose':
        operation := lambda -> int32 & {Choice} => choose() + delta * 2
    let value: int32 = handle operation():
        effect Choice.pick() => resume 2
    print(value)
""",
        expected,
        input_data=f"{answer}\n",
    )
