"""Continuation composition across effectful calls."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_program, run_with_asan


pytestmark = [pytest.mark.e2e, E2E_SKIP]


@pytest.mark.parametrize("producer", ["perform Choice.read()", "read()"])
def test_effectful_binding_coerces_string_to_option(tmp_path: Path, producer: str) -> None:
    # docs/examples/04-expert/20-effects.sl: resumed bindings use the declared destination type.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn read() -> string:
        ...

fn read() -> string & {Choice}:
    return perform Choice.read()

fn choose() -> Option[string] & {Choice}:
    let picked: Option[string] = PRODUCER
    return picked

fn main() -> None:
    let text: string = input()
    let expected: Option[string] = text
    let result: Option[string] = handle choose():
        effect Choice.read():
            let first: Option[string] = resume text
            let second: Option[string] = resume text
            return first
    print(result == expected)
    print(text)
""".replace("PRODUCER", producer),
        "true\nowned\n",
        input_data="owned\n",
    )


def test_effectful_call_releases_bound_set_after_each_resume(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: owned call results are released after each branch.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn read() -> set[int32]:
        ...

fn read() -> set[int32] & {Choice}:
    return perform Choice.read()

fn choose() -> int32 & {Choice}:
    let values: set[int32] = read()
    return int32(len(values))

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.read():
            let first: int32 = resume {1, 2}
            let second: int32 = resume {3}
            return first + second
    print(result)
""",
        "3\n",
    )


@pytest.mark.parametrize("local", [True, False])
def test_effectful_call_with_owned_record(tmp_path: Path, local: bool) -> None:
    # docs/examples/04-expert/20-effects.sl: owned records survive suspension.
    choose = (
        "fn choose() -> int32 & {Choice}:\n"
        "    let box: Box = Box {value: 3}\n"
        "    let picked: int32 = perform Choice.pick()\n"
        "    return box.value + picked\n"
        if local
        else "fn choose(box: Box) -> int32 & {Choice}:\n"
        "    let picked: int32 = perform Choice.pick()\n"
        "    return box.value + picked\n"
    )
    call = "choose()" if local else "choose(Box {value: 3})"
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

record Box:
    value: int32

CHOOSE
fn main() -> None:
    let result: int32 = handle CALL:
        effect Choice.pick():
            let first: int32 = resume 1
            let second: int32 = resume 2
            return first + second
    print(result)
""".replace("CHOOSE", choose).replace("CALL", call),
        "9\n",
    )


def test_effectful_call_with_owned_record_managed_field(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: temporary records retain managed fields per resume.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

record Box:
    label: string

fn choose(box: Box) -> int32 & {Choice}:
    let picked: int32 = perform Choice.pick()
    print(box.label)
    return picked

fn main() -> None:
    let label: string = input()
    let result: int32 = handle choose(Box {label: label}):
        effect Choice.pick():
            let first: int32 = resume 1
            let second: int32 = resume 2
            return first + second
    print(result)
    print(label)
""",
        "owned\nowned\n3\nowned\n",
        input_data="owned\n",
    )


def test_generic_bound_is_available_inside_handler_clause(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: handler clauses keep enclosing generic bounds.
    run_with_asan(
        tmp_path,
        """protocol Named:
    label: string

record Box:
    label: string

effect Start:
    fn go() -> int32:
        ...

effect Choice:
    fn read(value: Named) -> int32:
        ...

fn start() -> int32 & {Start}:
    return perform Start.go()

fn route[T: Named](value: T) -> int32 & {Choice}:
    return handle start():
        effect Start.go():
            print(value.label)
            return perform Choice.read(value)

fn main() -> None:
    let label: string = input()
    let box: Box = Box {label: label}
    let result: int32 = handle route[Box](box):
        effect Choice.read(argument):
            print(argument.label)
            let first: int32 = resume 1
            let second: int32 = resume 2
            return first + second
    print(result)
""",
        "owned\nowned\n3\n",
        input_data="owned\n",
    )


def test_decorated_effectful_function_can_be_replaced_by_pure_callable(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: decorated call uses replacement effects.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn replace(callback: Callable[int32] & {Choice}) -> (Callable[int32]):
    return lambda -> int32 => 7

@replace
fn choose() -> int32 & {Choice}:
    return perform Choice.pick()

fn main() -> None:
    print(choose())
""",
        "7\n",
    )


def test_decorated_pure_function_can_be_replaced_by_effectful_callable(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: replacement effects reach handlers.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn replace(callback: Callable[int32]) -> (Callable[int32] & {Choice}):
    return lambda -> int32 & {Choice} => perform Choice.pick()

@replace
fn choose() -> int32:
    return 1

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick() => resume 7
    print(result)
""",
        "7\n",
    )


def test_decorated_effectful_function_uses_replacement_body(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: handler dispatches to replacement.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn replace(callback: Callable[int32] & {Choice}) -> (Callable[int32] & {Choice}):
    return lambda -> int32 & {Choice} => perform Choice.pick()

@replace
fn choose() -> int32 & {Choice}:
    return perform Choice.pick() + 100

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick() => resume 7
    print(result)
""",
        "7\n",
    )


def test_forward_decorated_effectful_call_runs_replacement(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: forward calls retain replacement effects.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn caller() -> int32 & {Choice}:
    return choose()

fn replace(callback: Callable[int32]) -> (Callable[int32] & {Choice}):
    return lambda -> int32 & {Choice} => perform Choice.pick()

@replace
fn choose() -> int32:
    return 1

fn main() -> None:
    let result: int32 = handle caller():
        effect Choice.pick() => resume 7
    print(result)
""",
        "7\n",
    )


def test_decorated_effectful_none_function_resumes(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: decorated None calls use tagged outcomes.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn tick() -> None:
        ...

fn replace(callback: Callable[None]) -> (Callable[None] & {Choice}):
    return lambda -> None & {Choice} => perform Choice.tick()

@replace
fn work() -> None:
    print('wrong')
    return None

fn main() -> None:
    handle work():
        effect Choice.tick():
            print('handled')
            return resume None
    print('done')
""",
        "handled\ndone\n",
    )


def test_pure_decorator_keeps_effectful_defaults(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: omitted defaults keep their effects.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn replace(callback: Callable[int32, int32] & {Choice}) -> (Callable[int32, int32]):
    return lambda value: int32 -> int32 => value

@replace
fn choose(value: int32 = perform Choice.pick()) -> int32 & {Choice}:
    return perform Choice.pick()

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick() => resume 7
    print(result)
    print(choose(9))
""",
        "7\n9\n",
    )


def test_stacked_decorators_apply_replacement_effects_in_order(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: nested decorators retain the final callable ABI.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn make_effectful(callback: Callable[int32]) -> (Callable[int32] & {Choice}):
    return lambda -> int32 & {Choice} => perform Choice.pick()

fn make_pure(callback: Callable[int32] & {Choice}) -> (Callable[int32]):
    return lambda -> int32 => 7

@make_pure
@make_effectful
fn choose() -> int32:
    return 1

fn main() -> None:
    print(choose())
""",
        "7\n",
    )


def test_effectful_generic_function_preserves_original_for_decorator(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: decorated generic bodies retain their effect ABI.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn wrap[T](callback: Callable[T, T] & {Choice}) -> (Callable[T, T] & {Choice}):
    return callback

@wrap
fn choose[T](value: T) -> T & {Choice}:
    perform Choice.pick()
    return value

fn main() -> None:
    let result: int32 = handle choose[int32](42):
        effect Choice.pick() => resume 0
    print(result)
""",
        "42\n",
    )


def test_generic_decorator_can_add_callable_effect(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: generic decorators preserve callable ABI.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn wrap[T](callback: Callable[T]) -> (Callable[T] & {Choice}):
    return lambda -> T & {Choice} => callback()

@wrap
fn choose() -> int32:
    return 7

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick() => resume 1
    print(result)
""",
        "7\n",
    )


def test_imported_decorated_callable_preserves_replacement_effects(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: decorated callable effects cross modules.
    (tmp_path / "lib.sl").write_text("""effect Choice:
    fn pick() -> int32:
        ...

export Choice

fn replace(callback: Callable[int32]) -> (Callable[int32] & {Choice}):
    return lambda -> int32 & {Choice} => perform Choice.pick()

@replace
fn choose() -> int32:
    return 1

export choose
""")
    result = run_program(
        tmp_path,
        """from lib import Choice, choose

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick() => resume 7
    print(result)
""",
        capture_native_output=True,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == "7\n"


def test_parameterized_effectful_lambda_runs_through_callable(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: callable effects propagate.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick(value: int32) -> int32:
        ...

fn apply(callback: Callable[int32, int32] & {Choice}) -> int32 & {Choice}:
    return callback(4)

fn main() -> None:
    let callback: Callable[int32, int32] & {Choice} = lambda n: int32 -> int32 & {Choice} => perform Choice.pick(n)
    let result: int32 = handle apply(callback):
        effect Choice.pick(value) => resume value + 3
    print(result)
""",
        "7\n",
    )


def test_parameterized_effectful_lambda_evaluates_operation_expression(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: arguments evaluate before suspension.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick(value: int32) -> int32:
        ...

fn apply(callback: Callable[int32, int32] & {Choice}) -> int32 & {Choice}:
    return callback(4)

fn main() -> None:
    let callback: Callable[int32, int32] & {Choice} = lambda n: int32 -> int32 & {Choice} => perform Choice.pick(n + 1)
    let result: int32 = handle apply(callback):
        effect Choice.pick(value) => resume value + 3
    print(result)
""",
        "8\n",
    )


def test_parameterized_effectful_lambda_retains_managed_operation_argument(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: operation arguments survive suspension.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick(value: string) -> string:
        ...

fn apply(callback: Callable[string, string] & {Choice}, value: string) -> string & {Choice}:
    return callback(value)

fn main() -> None:
    let value: string = input()
    let callback: Callable[string, string] & {Choice} = lambda n: string -> string & {Choice} => perform Choice.pick(n)
    let result: string = handle apply(callback, value):
        effect Choice.pick(text) => resume text
    print(result)
    print(value)
""",
        "owned\nowned\n",
        input_data="owned\n",
    )


def test_effectful_lambda_resumes_optional_result(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: callable results preserve supported ABI.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn read(value: string) -> Option[string]:
        ...

fn main() -> None:
    let callback: Callable[string, Option[string]] & {Choice} = lambda text: string -> Option[string] & {Choice} => perform Choice.read(text)
    let result: Option[string] = handle callback('owned'):
        effect Choice.read(value) => resume value
    let expected: Option[string] = 'owned'
    print(result == expected)
""",
        "true\n",
    )


@pytest.mark.parametrize(
    ("outer_clause", "expected"),
    [
        ("effect Choice.second() => resume 2", "after\n3\n"),
        (
            "effect Choice.second():\n            let first: int32 = resume 2\n            let second: int32 = resume 3\n            return first + second",
            "after\nafter\n7\n",
        ),
        ("effect Choice.second() => abort 9", "9\n"),
    ],
)
def test_continuation_after_nested_handle_propagates_outer_effect(
    tmp_path: Path, outer_clause: str, expected: str
) -> None:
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
    let result: int32 = handle callback():
        effect Choice.first() => resume 1
    print('after')
    return result

fn main() -> None:
    let result: int32 = handle route(choose):
        effect Choice.first() => resume 0
        OUTER_CLAUSE
    print(result)
""".replace("OUTER_CLAUSE", outer_clause),
        expected,
    )


def test_nested_handle_argument_assignment_updates_each_continuation(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...

fn choose(value: int32) -> int32 & {Choice}:
    perform Choice.first()
    perform Choice.second()
    return value

fn route(callback: Callable[int32, int32] & {Choice}) -> int32 & {Choice}:
    let seen: int32 = 0
    let result: int32 = handle callback((seen := seen + 1)):
        effect Choice.first() => resume 0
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
        "1\n1\n2\n",
    )


@pytest.mark.parametrize(("kind", "argument", "expected"), [("int32", "42", "42\n"), ("string", "'owned'", "owned\n")])
def test_generic_effectful_function_resumes_specialized_value(
    tmp_path: Path, kind: str, argument: str, expected: str
) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose[T](value: T) -> T & {Choice}:
    perform Choice.pick()
    return value

fn main() -> None:
    let value: KIND = handle choose[KIND](ARGUMENT):
        effect Choice.pick():
            let first: KIND = resume 1
            let second: KIND = resume 2
            return first
    print(value)
""".replace("KIND", kind).replace("ARGUMENT", argument),
        expected,
    )


@pytest.mark.parametrize("mode", ["single", "multishot", "abort"])
def test_generic_handler_clause_retains_specialized_managed_local(tmp_path: Path, mode: str) -> None:
    # docs/examples/04-expert/20-effects.sl: generic clause locals survive outer suspension.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...

fn choose() -> string & {Choice}:
    perform Choice.first()
    return 'unused'

fn route[T](value: T, callback: Callable[T] & {Choice}) -> T & {Choice}:
    return handle callback():
        effect Choice.first():
            let saved: T = value
            perform Choice.second()
            return saved

fn main() -> None:
    let label: string = input()
    let result: string = handle route[string](label, choose):
        effect Choice.first() => resume 0
        SECOND_HANDLER
    print(result)
    print(label)
""".replace(
            "SECOND_HANDLER",
            "effect Choice.second():\n"
            "            let first: string = resume 1\n"
            "            let second: string = resume 2\n"
            "            return first"
            if mode == "multishot"
            else "effect Choice.second() => abort label"
            if mode == "abort"
            else "effect Choice.second() => resume 1",
        ),
        "owned\nowned\n",
        input_data="owned\n",
    )


def test_generic_handler_clause_retains_specialized_list_local(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: generic clause frame owns managed aggregates.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...

fn choose() -> list[int32] & {Choice}:
    perform Choice.first()
    return [0]

fn route[T](value: T, callback: Callable[T] & {Choice}) -> T & {Choice}:
    return handle callback():
        effect Choice.first():
            let saved: T = value
            perform Choice.second()
            return saved

fn main() -> None:
    let values: list[int32] = [1, 2]
    let result: list[int32] = handle route[list[int32]](values, choose):
        effect Choice.first() => resume 0
        effect Choice.second():
            let first: list[int32] = resume 1
            let second: list[int32] = resume 2
            return first
    print(len(result))
    print(len(values))
""",
        "2\n2\n",
    )


def test_generic_effectful_function_keeps_distinct_specializations(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose[T](value: T) -> T & {Choice}:
    perform Choice.pick()
    return value

fn main() -> None:
    let number: int32 = handle choose[int32](42):
        effect Choice.pick() => resume 1
    let text: string = handle choose[string]('owned'):
        effect Choice.pick():
            let first: string = resume 1
            let second: string = resume 2
            return first
    print(number)
    print(text)
""",
        "42\nowned\n",
    )


def test_generic_effectful_function_retains_value_through_effectful_call(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn pick() -> int32 & {Choice}:
    return perform Choice.pick()

fn choose[T](value: T) -> T & {Choice}:
    let picked: int32 = pick()
    return value

fn main() -> None:
    let text: string = handle choose[string]('owned'):
        effect Choice.pick():
            let first: string = resume 1
            let second: string = resume 2
            return first
    print(text)
""",
        "owned\n",
    )


def test_generic_effectful_forwarder_propagates_resume(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn pick() -> int32 & {Choice}:
    return perform Choice.pick()

fn forward[T](value: T) -> int32 & {Choice}:
    return pick()

fn main() -> None:
    let result: int32 = handle forward[string]('owned'):
        effect Choice.pick() => resume 7
    print(result)
""",
        "7\n",
    )


def test_generic_effectful_function_clones_managed_local(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose[T](value: T) -> T & {Choice}:
    let copy: T = value
    perform Choice.pick()
    return copy

fn main() -> None:
    let text: string = handle choose[string]('owned'):
        effect Choice.pick():
            let first: string = resume 1
            let second: string = resume 2
            return first
    print(text)
""",
        "owned\n",
    )


def test_generic_effectful_function_clones_optional_managed_local(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose[T](value: Option[T]) -> Option[T] & {Choice}:
    let copy: Option[T] = value
    perform Choice.pick()
    return copy

fn main() -> None:
    let text: Option[string] = 'owned'
    let result: Option[string] = handle choose[string](text):
        effect Choice.pick():
            let first: Option[string] = resume 1
            let second: Option[string] = resume 2
            return first
    print(result == text)
""",
        "true\n",
    )


def test_generic_effectful_function_clones_result_managed_local(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose[T](value: Result[T, string]) -> Result[T, string] & {Choice}:
    let copy: Result[T, string] = value
    perform Choice.pick()
    return copy

fn main() -> None:
    let text: Result[string, string] = Ok('owned')
    let result: Result[string, string] = handle choose[string](text):
        effect Choice.pick():
            let first: Result[string, string] = resume 1
            let second: Result[string, string] = resume 2
            return first
    match result:
        Ok(value) => print(value)
        _ => print('unexpected')
""",
        "owned\n",
    )


def test_generic_effectful_function_runs_finally_for_each_frame(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose[T](value: T, label: string) -> T & {Choice}:
    try:
        perform Choice.pick()
        return value
    finally:
        print(label)

fn main() -> None:
    let text: string = handle choose[string]('owned', 'cleanup'):
        effect Choice.pick():
            let first: string = resume 1
            let second: string = resume 2
            return first
    print(text)
""",
        "cleanup\ncleanup\ncleanup\nowned\n",
    )


def test_generic_effectful_cleanup_retains_local_per_frame(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose[T](value: T) -> int32 & {Choice}:
    try:
        return perform Choice.pick()
    finally:
        let copy: T = value
        copy := value

fn main() -> None:
    let result: int32 = handle choose[string]('owned'):
        effect Choice.pick():
            let first: int32 = resume 1
            let second: int32 = resume 2
            return first + second
    print(result)
""",
        "3\n",
    )


def test_generic_effectful_calls_propagate_specialized_managed_value(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose[T](value: T) -> T & {Choice}:
    perform Choice.pick()
    return value

fn wrap[T](value: T) -> T & {Choice}:
    return choose[T](value)

fn main() -> None:
    let result: string = handle wrap[string]('owned'):
        effect Choice.pick():
            let first: string = resume 1
            let second: string = resume 2
            return first
    print(result)
""",
        "owned\n",
    )


def test_generic_effectful_call_binds_specialized_managed_result(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose[T](value: T) -> T & {Choice}:
    perform Choice.pick()
    return value

fn wrap[T](value: T) -> T & {Choice}:
    let result: T = choose[T](value)
    return result

fn main() -> None:
    let result: string = handle wrap[string]('owned'):
        effect Choice.pick():
            let first: string = resume 1
            let second: string = resume 2
            return first
    print(result)
""",
        "owned\n",
    )


def test_generic_effectful_call_binds_specialized_optional_result(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose[T](value: Option[T]) -> Option[T] & {Choice}:
    perform Choice.pick()
    return value

fn wrap[T](value: Option[T]) -> Option[T] & {Choice}:
    let result: Option[T] = choose[T](value)
    return result

fn main() -> None:
    let text: Option[string] = 'owned'
    let result: Option[string] = handle wrap[string](text):
        effect Choice.pick():
            let first: Option[string] = resume 1
            let second: Option[string] = resume 2
            return first
    print(result == text)
""",
        "true\n",
    )


def test_discarded_effectful_call_releases_optional_result(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose(label: string) -> Option[string] & {Choice}:
    let value: Option[string] = label
    perform Choice.pick()
    return value

fn wrap(label: string) -> int32 & {Choice}:
    let _ = choose(label)
    return 7

fn main() -> None:
    let label: string = input()
    let result: int32 = handle wrap(label):
        effect Choice.pick():
            let first: int32 = resume 1
            let second: int32 = resume 2
            return first + second
    print(result)
""",
        "14\n",
        input_data="owned\n",
    )


def test_discarded_effectful_call_releases_result_error(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose(label: string) -> Result[int32, string] & {Choice}:
    let value: Result[int32, string] = Err(label)
    perform Choice.pick()
    return value

fn wrap(label: string) -> int32 & {Choice}:
    let _ = choose(label)
    return 7

fn main() -> None:
    let label: string = input()
    let result: int32 = handle wrap(label):
        effect Choice.pick():
            let first: int32 = resume 1
            let second: int32 = resume 2
            return first + second
    print(result)
""",
        "14\n",
        input_data="owned\n",
    )


@pytest.mark.parametrize("label_type", ["string", "Option[string]"])
def test_discarded_perform_releases_optional_result(tmp_path: Path, label_type: str) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> Option[string]:
        ...

fn choose() -> int32 & {Choice}:
    perform Choice.pick()
    return 7

fn main() -> None:
    let label: LABEL_TYPE = input()
    let result: int32 = handle choose():
        effect Choice.pick():
            let first: int32 = resume label
            let second: int32 = resume label
            return first + second
    print(result)
""".replace("LABEL_TYPE", label_type),
        "14\n",
        input_data="owned\n",
    )


def test_effectful_function_widens_return_after_suspend(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose(value: int32) -> int64 & {Choice}:
    perform Choice.pick()
    return value

fn main() -> None:
    let result: int64 = handle choose(42):
        effect Choice.pick() => resume 1
    print(result)
""",
        "42\n",
    )


def test_effectful_function_wraps_borrowed_optional_return_after_suspend(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose(value: string) -> Option[string] & {Choice}:
    perform Choice.pick()
    return value

fn main() -> None:
    let value: string = input()
    let result: Option[string] = handle choose(value):
        effect Choice.pick():
            let first: Option[string] = resume 1
            let second: Option[string] = resume 2
            return first
    let expected: Option[string] = value
    print(result == expected)
""",
        "true\n",
        input_data="owned\n",
    )


def test_effectful_function_widens_perform_return(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> int64 & {Choice}:
    return perform Choice.pick()

fn main() -> None:
    let result: int64 = handle choose():
        effect Choice.pick() => resume 42
    print(result)
""",
        "42\n",
    )


def test_handler_widens_resumed_integer_value(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int64:
        ...

fn choose() -> int64 & {Choice}:
    return perform Choice.pick()

fn main() -> None:
    let answer: int32 = 42
    let result: int64 = handle choose():
        effect Choice.pick():
            let first: int64 = resume answer
            let second: int64 = resume answer
            return first + second
    print(result)
""",
        "84\n",
    )


def test_runtime_handler_widens_resumed_integer_value(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int64:
        ...

fn choose() -> int64 & {Choice}:
    let first: int64 = perform Choice.pick()
    let second: int64 = perform Choice.pick()
    return first + second

fn main() -> None:
    let answer: int32 = -1
    let result: int64 = handle choose():
        effect Choice.pick():
            let branch: int64 = resume answer
            return branch
    print(result)
""",
        "-2\n",
    )


@pytest.mark.parametrize(
    ("clause", "expected"),
    [
        ("effect Choice.pick():\n            let branch: int64 = resume answer\n            return branch", "-2\n"),
        ("effect Choice.pick() => resume answer", "-2\n"),
        ("effect Choice.pick() => abort answer", "-1\n"),
    ],
)
def test_dynamic_handler_widens_resumed_integer_value(tmp_path: Path, clause: str, expected: str) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int64:
        ...

fn choose() -> int64 & {Choice}:
    let first: int64 = perform Choice.pick()
    let second: int64 = perform Choice.pick()
    return first + second

fn factory(callback: Callable[int64] & {Choice}) -> (Callable[int64] & {Choice}):
    let alias: Callable[int64] & {Choice} = callback
    alias := choose
    return alias

fn main() -> None:
    let answer: int32 = -1
    let operation: Callable[int64] & {Choice} = factory(choose)
    let result: int64 = handle operation():
        CLAUSE
    print(result)
""".replace("CLAUSE", clause),
        expected,
    )


def test_dynamic_managed_handler_widens_resumed_integer_value(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int64:
        ...

fn choose() -> string & {Choice}:
    let first: int64 = perform Choice.pick()
    let second: int64 = perform Choice.pick()
    return `value:{first + second}`

fn factory(callback: Callable[string] & {Choice}) -> (Callable[string] & {Choice}):
    let alias: Callable[string] & {Choice} = callback
    alias := choose
    return alias

fn main() -> None:
    let answer: int32 = -1
    let operation: Callable[string] & {Choice} = factory(choose)
    let result: string = handle operation():
        effect Choice.pick() => resume answer
    print(result)
""",
        "value:-2\n",
    )


def test_dynamic_handler_widens_byte_without_sign_extension(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int64:
        ...

fn choose() -> int64 & {Choice}:
    let first: int64 = perform Choice.pick()
    let second: int64 = perform Choice.pick()
    return first + second

fn factory(callback: Callable[int64] & {Choice}) -> (Callable[int64] & {Choice}):
    let alias: Callable[int64] & {Choice} = callback
    alias := choose
    return alias

fn main() -> None:
    let answer: byte = b'\\xff'
    let operation: Callable[int64] & {Choice} = factory(choose)
    let result: int64 = handle operation():
        effect Choice.pick() => resume answer
    print(result)
""",
        "510\n",
    )


@pytest.mark.parametrize(("answer", "expected"), [("-1", "-2\n"), ("1", "1\n")])
def test_dynamic_handler_widens_conditional_resume_and_abort(tmp_path: Path, answer: str, expected: str) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int64:
        ...

fn choose() -> int64 & {Choice}:
    let first: int64 = perform Choice.pick()
    let second: int64 = perform Choice.pick()
    return first + second

fn factory(callback: Callable[int64] & {Choice}) -> (Callable[int64] & {Choice}):
    let alias: Callable[int64] & {Choice} = callback
    alias := choose
    return alias

fn main() -> None:
    let answer: int32 = ANSWER
    let operation: Callable[int64] & {Choice} = factory(choose)
    let result: int64 = handle operation():
        effect Choice.pick():
            if answer < 0:
                return resume answer
            else:
                abort answer
    print(result)
""".replace("ANSWER", answer),
        expected,
    )


def test_handler_conditional_wraps_resumed_optional_value(tmp_path: Path) -> None:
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
            if label == 'owned':
                return resume label
            else:
                return resume None
    print(result)
""",
        "7\n",
        input_data="owned\n",
    )


def test_handler_conditional_binds_implicitly_optional_resume(tmp_path: Path) -> None:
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
            if label == 'owned':
                let branch: int32 = resume label
                return branch
            else:
                return resume None
    print(result)
""",
        "7\n",
        input_data="owned\n",
    )


def test_effectful_function_returns_none_option_after_suspend(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> Option[string] & {Choice}:
    perform Choice.pick()
    return None

fn main() -> None:
    let result: Option[string] = handle choose():
        effect Choice.pick() => resume 1
    let expected: Option[string] = None
    print(result == expected)
""",
        "true\n",
    )


def test_effectful_function_wraps_performed_string_in_option(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> string:
        ...

fn choose() -> Option[string] & {Choice}:
    return perform Choice.pick()

fn main() -> None:
    let value: string = input()
    let result: Option[string] = handle choose():
        effect Choice.pick():
            let first: Option[string] = resume value
            let second: Option[string] = resume value
            return first
    let expected: Option[string] = value
    print(result == expected)
""",
        "true\n",
        input_data="owned\n",
    )


def test_dynamic_cps_sequences_effectful_calls_with_multishot(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn pick() -> int32 & {Choice}:
    return perform Choice.pick()

fn choose() -> int32 & {Choice}:
    print('prefix')
    let first: int32 = pick()
    print(first)
    let second: int32 = pick()
    return first + second

fn factory(callback: Callable[int32] & {Choice}) -> (Callable[int32] & {Choice}):
    let alias: Callable[int32] & {Choice} = callback
    alias := choose
    return alias

fn main() -> None:
    let operation: Callable[int32] & {Choice} = factory(choose)
    let result: int32 = handle operation():
        effect Choice.pick():
            let left: int32 = resume 1
            let right: int32 = resume 2
            return left + right
    print(result)
""",
        "prefix\n1\n2\n12\n",
    )


def test_dynamic_cps_call_stages_retain_managed_argument(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick(text: string) -> int32:
        ...

fn pick(label: string) -> int32 & {Choice}:
    return perform Choice.pick(label)

fn choose(label: string) -> int32 & {Choice}:
    let first: int32 = pick(label)
    let second: int32 = pick(label)
    return first + second + int32(len(label))

fn factory(callback: Callable[string, int32] & {Choice}) -> (Callable[string, int32] & {Choice}):
    let alias: Callable[string, int32] & {Choice} = callback
    alias := choose
    return alias

fn main() -> None:
    let operation: Callable[string, int32] & {Choice} = factory(choose)
    let result: int32 = handle operation('owned'):
        effect Choice.pick(text) => resume int32(len(text))
    print(result)
""",
        "15\n",
    )


def test_direct_multistage_effectful_calls_reach_handler(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn pick() -> int32 & {Choice}:
    return perform Choice.pick()

fn choose() -> int32 & {Choice}:
    let first: int32 = pick()
    let second: int32 = pick()
    return first + second

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick() => resume 2
    print(result)
""",
        "4\n",
    )


def test_effectful_call_after_perform_preserves_caller_frame(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second(value: int32) -> int32:
        ...

fn helper(value: int32) -> int32 & {Choice}:
    return perform Choice.second(value)

fn choose() -> int32 & {Choice}:
    let first: int32 = perform Choice.first()
    let second: int32 = helper(first)
    return first + second

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.first():
            let left: int32 = resume 1
            let right: int32 = resume 2
            return left + right
        effect Choice.second(value) => resume value + 3
    print(result)
""",
        "12\n",
    )


def test_perform_argument_can_suspend_before_outer_operation(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...
    fn report(value: int32) -> int32:
        ...

fn choose() -> int32 & {Choice}:
    return perform Choice.report(perform Choice.pick())

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick() => resume 2
        effect Choice.report(value) => resume value + 3
    print(result)
""",
        "5\n",
    )


def test_perform_argument_keeps_earlier_argument_once_across_multishot(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...
    fn report(left: int32, right: int32) -> int32:
        ...

fn prefix() -> int32:
    print('prefix')
    return 10

fn choose() -> int32 & {Choice}:
    return perform Choice.report(prefix(), perform Choice.pick())

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick():
            let first: int32 = resume 1
            let second: int32 = resume 2
            return first + second
        effect Choice.report(left, right) => resume left + right
    print(result)
""",
        "prefix\n23\n",
    )


def test_managed_operation_result_after_nested_perform(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...
    fn label(value: int32) -> string:
        ...

fn choose() -> string & {Choice}:
    return perform Choice.label(perform Choice.pick())

fn main() -> None:
    let result: string = handle choose():
        effect Choice.pick() => resume 7
        effect Choice.label(value) => resume `item {value}`
    print(result)
""",
        "item 7\n",
    )


def test_managed_nested_perform_multishot_with_scalar_binding(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...
    fn label(value: int32) -> string:
        ...

fn choose() -> string & {Choice}:
    return perform Choice.label(perform Choice.pick())

fn main() -> None:
    let result: string = handle choose():
        effect Choice.pick():
            let first: string = resume 1
            let second: string = resume 2
            print(first)
            print(second)
            return second
        effect Choice.label(value) => resume `item {value}`
    print(result)
""",
        "item 1\nitem 2\nitem 2\n",
    )


def test_effectful_calls_transfer_finally_between_frames(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn pick() -> int32 & {Choice}:
    return perform Choice.pick()

fn choose(label: string) -> int32 & {Choice}:
    try:
        let first: int32 = pick()
        let second: int32 = pick()
        return first + second + int32(len(label))
    finally:
        print(label)

fn factory(callback: Callable[string, int32] & {Choice}) -> (Callable[string, int32] & {Choice}):
    let alias: Callable[string, int32] & {Choice} = callback
    alias := choose
    return alias

fn main() -> None:
    let operation: Callable[string, int32] & {Choice} = factory(choose)
    let result: int32 = handle operation('x'):
        effect Choice.pick():
            let left: int32 = resume 1
            let right: int32 = resume 2
            return left + right
    print(result)
""",
        "x\nx\nx\nx\nx\nx\nx\n16\n",
    )


def test_call_after_perform_transfers_existing_finally(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn pick() -> int32 & {Choice}:
    return perform Choice.pick()

fn choose(label: string) -> int32 & {Choice}:
    try:
        let first: int32 = perform Choice.pick()
        let second: int32 = pick()
        return first + second + int32(len(label))
    finally:
        print(label)

fn factory(callback: Callable[string, int32] & {Choice}) -> (Callable[string, int32] & {Choice}):
    let alias: Callable[string, int32] & {Choice} = callback
    alias := choose
    return alias

fn main() -> None:
    let operation: Callable[string, int32] & {Choice} = factory(choose)
    let result: int32 = handle operation('x'):
        effect Choice.pick():
            let left: int32 = resume 1
            let right: int32 = resume 2
            return left + right
    print(result)
""",
        "x\nx\nx\nx\nx\nx\nx\n16\n",
    )


def test_effectful_method_calls_preserve_receiver(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn pick() -> int32 & {Choice}:
    return perform Choice.pick()

class Choices:
    value: int32 = 5

    fn choose(self) -> int32 & {Choice}:
        let first: int32 = pick()
        let second: int32 = pick()
        return first + second + self.value

fn main() -> None:
    let receiver: Choices = Choices()
    let result: int32 = handle receiver.choose():
        effect Choice.pick() => resume 2
    print(result)
""",
        "9\n",
    )


def test_dynamic_cps_composes_effectful_callable_parameter(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn pick() -> int32 & {Choice}:
    return perform Choice.pick()

fn choose(callback: Callable[int32] & {Choice}) -> int32 & {Choice}:
    let first: int32 = callback()
    let second: int32 = callback()
    return first + second

fn factory(callback: Callable[int32] & {Choice}) -> (Callable[int32] & {Choice}):
    let alias: Callable[int32] & {Choice} = callback
    alias := pick
    return alias

fn main() -> None:
    let operation: Callable[int32] & {Choice} = factory(pick)
    let result: int32 = handle choose(operation):
        effect Choice.pick():
            let left: int32 = resume 1
            let right: int32 = resume 2
            return left + right
    print(result)
""",
        "12\n",
    )


def test_dynamic_cps_call_stages_clone_captured_closure(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick(label: string) -> int32:
        ...

fn factory(label: string) -> (Callable[int32] & {Choice}):
    return lambda -> int32 & {Choice} => perform Choice.pick(label)

fn choose(callback: Callable[int32] & {Choice}) -> int32 & {Choice}:
    let first: int32 = callback()
    let second: int32 = callback()
    return first + second

fn main() -> None:
    let operation: Callable[int32] & {Choice} = factory('owned')
    let result: int32 = handle choose(operation):
        effect Choice.pick(label) => resume int32(len(label))
    print(result)
""",
        "10\n",
    )


def test_effectful_call_stages_release_owned_local_after_capture(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick(label: string) -> int32:
        ...

fn pick(label: string) -> int32 & {Choice}:
    return perform Choice.pick(label)

fn choose() -> int32 & {Choice}:
    let label: string = 'owned'
    let first: int32 = pick(label)
    let second: int32 = pick(label)
    return first + second + int32(len(label))

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick(label) => resume int32(len(label))
    print(result)
""",
        "15\n",
    )


def test_effectful_method_calls_compose_across_caller_stages(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

class Choices:
    value: int32 = 5

    fn pick(self) -> int32 & {Choice}:
        return perform Choice.pick()

fn choose(receiver: Choices) -> int32 & {Choice}:
    let first: int32 = receiver.pick()
    let second: int32 = receiver.pick()
    return first + second + receiver.value

fn main() -> None:
    let receiver: Choices = Choices()
    let result: int32 = handle choose(receiver):
        effect Choice.pick() => resume 1
    print(result)
""",
        "7\n",
    )


def test_effectful_calls_inside_loop_clone_caller_state(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn pick() -> int32 & {Choice}:
    return perform Choice.pick()

fn choose() -> int32 & {Choice}:
    let total: int32 = 0
    for index in 0..3:
        let picked: int32 = pick()
        total := total + picked
    return total

fn factory(callback: Callable[int32] & {Choice}) -> (Callable[int32] & {Choice}):
    let alias: Callable[int32] & {Choice} = callback
    alias := choose
    return alias

fn main() -> None:
    let operation: Callable[int32] & {Choice} = factory(choose)
    let result: int32 = handle operation():
        effect Choice.pick():
            let left: int32 = resume 1
            let right: int32 = resume 2
            return left + right
    print(result)
""",
        "36\n",
    )


def test_effectful_method_calls_keep_dynamic_override_dispatch(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...

class Base:
    fn pick(self) -> int32 & {Choice}:
        return perform Choice.first()

class Child(Base):
    override fn pick(self) -> int32 & {Choice}:
        return perform Choice.second()

fn choose(receiver: Base) -> int32 & {Choice}:
    let first: int32 = receiver.pick()
    let second: int32 = receiver.pick()
    return first + second

fn main() -> None:
    let receiver: Base = Child()
    let result: int32 = handle choose(receiver):
        effect Choice.first() => resume 99
        effect Choice.second() => resume 2
    print(result)
""",
        "4\n",
    )


def test_effectful_boolean_calls_compose_across_stages(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn ready() -> bool:
        ...

fn check() -> bool & {Choice}:
    return perform Choice.ready()

fn choose() -> bool & {Choice}:
    let first: bool = check()
    let second: bool = check()
    return first == second

fn main() -> None:
    let result: bool = handle choose():
        effect Choice.ready() => resume true
    print(result)
""",
        "true\n",
    )


def test_effectful_string_calls_transfer_owned_results(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn read() -> string:
        ...

fn read() -> string & {Choice}:
    return perform Choice.read()

fn choose() -> string & {Choice}:
    let first: string = read()
    let second: string = read()
    return first

fn main() -> None:
    let result: string = handle choose():
        effect Choice.read() => resume 'owned'
    print(result)
""",
        "owned\n",
    )


def test_effectful_list_calls_transfer_owned_results(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn read() -> list[int32]:
        ...

fn read() -> list[int32] & {Choice}:
    return perform Choice.read()

fn choose() -> list[int32] & {Choice}:
    let first: list[int32] = read()
    let second: list[int32] = read()
    return first

fn main() -> None:
    let result: list[int32] = handle choose():
        effect Choice.read() => resume [1, 2]
    print(len(result))
""",
        "2\n",
    )


def test_effectful_int_call_continues_in_boolean_function(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn pick() -> int32 & {Choice}:
    return perform Choice.pick()

fn choose() -> bool & {Choice}:
    let picked: int32 = pick()
    return picked > 0

fn main() -> None:
    let result: bool = handle choose():
        effect Choice.pick() => resume 2
    print(result)
""",
        "true\n",
    )


def test_effectful_boolean_call_controls_integer_return(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn ready() -> bool:
        ...

fn check() -> bool & {Choice}:
    return perform Choice.ready()

fn choose() -> int32 & {Choice}:
    let ready: bool = check()
    if ready:
        return 10
    else:
        return 20

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.ready() => resume true
    print(result)
""",
        "10\n",
    )


def test_effectful_string_call_feeds_integer_return_without_leak(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn read() -> string:
        ...

fn read() -> string & {Choice}:
    return perform Choice.read()

fn choose() -> int32 & {Choice}:
    let label: string = read()
    return int32(len(label))

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.read() => resume 'owned'
    print(result)
""",
        "5\n",
    )


def test_effectful_list_call_feeds_integer_return_without_leak(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn read() -> list[int32]:
        ...

fn read() -> list[int32] & {Choice}:
    return perform Choice.read()

fn choose() -> int32 & {Choice}:
    let values: list[int32] = read()
    return int32(len(values))

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.read() => resume [1, 2]
    print(result)
""",
        "2\n",
    )


def test_effectful_none_call_continues_integer_function(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...
    fn log() -> None:
        ...

fn log() -> None & {Choice}:
    perform Choice.log()

fn choose() -> int32 & {Choice}:
    let picked: int32 = perform Choice.pick()
    log()
    return picked + 1

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick() => resume 2
        effect Choice.log() => resume None
    print(result)
""",
        "3\n",
    )


def test_cross_type_call_abort_exits_outer_handle(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn pick() -> int32 & {Choice}:
    return perform Choice.pick()

fn choose() -> bool & {Choice}:
    let picked: int32 = pick()
    return picked > 0

fn main() -> None:
    let result: bool = handle choose():
        effect Choice.pick() => abort true
    print(result)
""",
        "true\n",
    )


def test_effectful_result_call_transfers_owned_error_to_scalar_caller(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn helper(label: string) -> Result[int32, string] & {Choice}:
    let picked: int32 = perform Choice.pick()
    return Err(label)

fn choose(label: string) -> int32 & {Choice}:
    let result: Result[int32, string] = helper(label)
    return match result:
        Err(message) => int32(len(message))
        _ => 0

fn main() -> None:
    let label: string = 'owned'
    let result: int32 = handle choose(label):
        effect Choice.pick() => resume 1
    print(result)
    print(label)
""",
        "5\nowned\n",
    )


def test_effectful_class_call_transfers_owned_result_to_caller(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """class Box:
    value: int32 = 5

effect Choice:
    fn pick() -> int32:
        ...

fn make() -> Box:
    return Box()

fn helper() -> Box & {Choice}:
    let picked: int32 = perform Choice.pick()
    return make()

fn choose() -> int32 & {Choice}:
    let box: Box = helper()
    return box.value

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick() => resume 1
    print(result)
""",
        "5\n",
    )


@pytest.mark.parametrize(
    "clause",
    [
        "effect Choice.pick() => abort 7",
        "effect Choice.pick():\n            let branch: int32 = resume 1\n            abort 7",
    ],
)
def test_inner_abort_is_child_result_before_cross_type_continuation(tmp_path: Path, clause: str) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn pick() -> int32 & {Choice}:
    return perform Choice.pick()

fn child() -> int32 & {Choice}:
    return handle pick():
        CLAUSE

fn parent() -> bool & {Choice}:
    let value: int32 = child()
    return value == 7

fn main() -> None:
    let result: bool = handle parent():
        effect Choice.pick() => resume 99
    print(result)
""".replace("CLAUSE", clause),
        "true\n",
    )


def test_effect_operation_can_return_pure_callable(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> Callable[int32, int32]:
        ...

fn add(value: int32) -> int32:
    return value + 1

fn choose() -> Callable[int32, int32] & {Choice}:
    return perform Choice.pick()

fn main() -> None:
    let callback: Callable[int32, int32] = handle choose():
        effect Choice.pick() => resume add
    print(callback(41))
""",
        "42\n",
    )


def test_effect_operation_clones_callable_result_with_managed_capture(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> Callable[int32, int32]:
        ...

fn choose() -> Callable[int32, int32] & {Choice}:
    return perform Choice.pick()

fn main() -> None:
    let label: string = 'owned'
    let callback: Callable[int32, int32] = handle choose():
        effect Choice.pick():
            let first: Callable[int32, int32] = resume lambda value: int32 -> int32 => value + int32(len(label))
            let second: Callable[int32, int32] = resume lambda value: int32 -> int32 => value + 2
            return first
    print(callback(41))
""",
        "46\n",
    )


@pytest.mark.parametrize(
    ("answer", "expected"),
    [("add", "42\n"), ("lambda value: int32 -> int32 => value + int32(len(label))", "46\n")],
)
def test_callable_result_clause_propagates_to_outer_handler(tmp_path: Path, answer: str, expected: str) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> Callable[int32, int32]:
        ...

fn add(value: int32) -> int32:
    return value + 1

fn choose() -> Callable[int32, int32] & {Choice}:
    return perform Choice.pick()

fn route(callback: Callable[Callable[int32, int32]] & {Choice}) -> Callable[int32, int32] & {Choice}:
    return handle callback():
        effect Choice.pick():
            let outer: Callable[int32, int32] = perform Choice.pick()
            return resume outer

fn main() -> None:
    let label: string = 'owned'
    let callback: Callable[int32, int32] = handle route(choose):
        effect Choice.pick() => resume ANSWER
    print(callback(41))
""".replace("ANSWER", answer),
        expected,
    )
