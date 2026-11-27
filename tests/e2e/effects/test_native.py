from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_program, run_with_asan


pytestmark = [pytest.mark.e2e, E2E_SKIP]


def test_handler_without_perform_returns_computation_value(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """effect IO:
    fn read() -> string:
        ...

fn answer() -> int32:
    return 7

fn main() -> None:
    let value: int32 = handle answer():
        effect IO.read() => resume 'unused'
    print(value)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "7\n"


def test_handler_uses_shadowing_local_callable_instead_of_effectful_global(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    return perform Choice.pick()

fn constant() -> int32:
    return 7

fn main() -> None:
    let choose: Callable[int32] = constant
    let value: int32 = handle choose():
        effect Choice.pick() => resume 1
    print(value)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "7\n"


def test_native_direct_perform_resumes_once(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn main() -> None:
    let value: int32 = handle perform Choice.pick():
        effect Choice.pick() => resume 7
    print(value)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "7\n"


def test_native_direct_perform_can_abort_handle(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn main() -> None:
    let value: int32 = handle perform Choice.pick():
        effect Choice.pick() => abort 9
    print(value)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "9\n"


def test_native_direct_perform_binds_operation_argument(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """effect Choice:
    fn pick(value: int32) -> int32:
        ...

fn main() -> None:
    let value: int32 = handle perform Choice.pick(2):
        effect Choice.pick(choice) => resume choice + 1
    print(value)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "3\n"


def test_native_nested_handlers_keep_inner_operation_local(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn main() -> None:
    let value: int32 = handle perform Choice.pick():
        effect Choice.pick():
            let inner: int32 = handle perform Choice.pick():
                effect Choice.pick() => resume 2
            return resume inner
    print(value)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "2\n"


def test_direct_perform_widens_signed_operation_argument(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick(value: int64) -> int64:
        ...

fn main() -> None:
    let value: int32 = -1
    let result: int64 = handle perform Choice.pick(value):
        effect Choice.pick(argument):
            print(argument)
            return resume argument
    print(result)
""",
        "-1\n-1\n",
    )


def test_direct_none_resume_produces_absent_string_option(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: unit results become absent options.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> None:
        ...

fn main() -> None:
    let absent: Option[string] = None
    let result: Option[string] = handle perform Choice.pick():
        effect Choice.pick() => resume None
    print(result == absent)
""",
        "true\n",
    )


@pytest.mark.parametrize("via_callable", [False, True])
def test_direct_handler_rounds_computation_before_context(tmp_path: Path, via_callable: bool) -> None:
    # docs/examples/04-expert/20-effects.sl: handler result respects the computation ABI.
    operation = "int32" if via_callable else "float32"
    function = "fn choose() -> float32 & {Choice}:\n    return perform Choice.pick()\n\n" if via_callable else ""
    computation = "choose()" if via_callable else "perform Choice.pick()"
    action = "resume" if via_callable else "abort"
    run_with_asan(
        tmp_path,
        f"""effect Choice:
    fn pick() -> {operation}:
        ...

{function}fn main() -> None:
    let value: int32 = 16777217
    let result: float64 = handle {computation}:
        effect Choice.pick() => {action} value
    print(int32(result))
""",
        "16777216\n",
    )


def test_direct_resume_rounds_to_operation_type_before_context(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: convert operation result before contextual widening.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> float32:
        ...

fn main() -> None:
    let value: int32 = 16777217
    let result: float64 = handle perform Choice.pick():
        effect Choice.pick() => resume value
    print(int32(result))
""",
        "16777216\n",
    )


@pytest.mark.parametrize("action", ["resume", "abort"])
def test_direct_handler_widens_returned_signed_value(tmp_path: Path, action: str) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int64:
        ...

fn main() -> None:
    let value: int32 = -1
    let result: int64 = handle perform Choice.pick():
        effect Choice.pick() => ACTION value
    print(result)
""".replace("ACTION", action),
        "-1\n",
    )


def test_direct_handler_widens_resume_bindings(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int64:
        ...

fn main() -> None:
    let value: int32 = -2147483647
    let result: int64 = handle perform Choice.pick():
        effect Choice.pick():
            let first: int64 = resume value
            let second: int64 = resume value
            return first + second
    print(result)
""",
        "-4294967294\n",
    )


def test_direct_handler_widens_byte_without_sign_extension(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int64:
        ...

fn main() -> None:
    let value: byte = b'\\xff'
    let result: int64 = handle perform Choice.pick():
        effect Choice.pick() => resume value
    print(result)
""",
        "255\n",
    )


@pytest.mark.parametrize("action", ["resume", "abort"])
def test_direct_handler_promotes_integer_result_to_float(tmp_path: Path, action: str) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> float64:
        ...

fn main() -> None:
    let value: int32 = -1
    let result: float64 = handle perform Choice.pick():
        effect Choice.pick() => ACTION value
    let expected: float64 = -1.0
    print(result == expected)
""".replace("ACTION", action),
        "true\n",
    )


@pytest.mark.parametrize("expression", ["value.get()", "value.value"])
def test_direct_handler_preserves_method_or_field_result(tmp_path: Path, expression: str) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> string:
        ...

class Box:
    value: string
    fn new(value: string):
        self.value = value
    fn get(self) -> string:
        return self.value

fn main() -> None:
    let label: string = input()
    let value: Box = Box(label)
    let result: string = handle perform Choice.pick():
        effect Choice.pick() => resume EXPRESSION
    print(result)
""".replace("EXPRESSION", expression),
        "owned\n",
        input_data="owned\n",
    )


def test_direct_perform_wraps_borrowed_optional_argument(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick(value: Option[string]) -> int32:
        ...

fn main() -> None:
    let label: string = input()
    let expected: Option[string] = label
    let result: int32 = handle perform Choice.pick(label):
        effect Choice.pick(argument):
            print(argument == expected)
            return resume 1
    print(label)
    print(result)
""",
        "true\nowned\n1\n",
        input_data="owned\n",
    )


def test_direct_perform_borrows_protocol_argument_without_freeing_source(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """protocol Sized:
    value: int32

class Box:
    value: int32 = 42

effect Choice:
    fn pick(value: Sized) -> int32:
        ...

fn main() -> None:
    let value: Box = Box()
    let result: int32 = handle perform Choice.pick(value):
        effect Choice.pick(argument):
            print(argument.value)
            return resume 1
    print(value.value)
    print(result)
""",
        "42\n42\n1\n",
    )


def test_direct_handler_releases_discarded_pure_call_result(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn decorate(label: string) -> string:
    return `value:{label}`

fn main() -> None:
    let label: string = input()
    let result: int32 = handle perform Choice.pick():
        effect Choice.pick():
            decorate(label)
            return resume 1
    print(result)
""",
        "1\n",
        input_data="owned\n",
    )


def test_direct_perform_evaluates_arguments_before_binding_handler_names(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick(first: int32, second: int32) -> int32:
        ...

fn main() -> None:
    let first: int32 = 10
    let result: int32 = handle perform Choice.pick(1, first):
        effect Choice.pick(first, second) => resume second
    print(result)
""",
        "10\n",
    )


def test_native_effect_in_handler_clause_reaches_outer_handler(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    return perform Choice.pick()

fn inner() -> int32 & {Choice}:
    return handle choose():
        effect Choice.pick():
            let answer: int32 = perform Choice.pick()
            return resume answer

fn main() -> None:
    let value: int32 = handle inner():
        effect Choice.pick() => resume 7
    print(value)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "7\n"


@pytest.mark.parametrize(("flag", "expected"), [("true", "12\n"), ("false", "7\n")])
def test_native_conditional_perform_only_suspends_taken_branch(tmp_path: Path, flag: str, expected: str) -> None:
    result = run_program(
        tmp_path,
        f"""effect Choice:
    fn pick() -> int32:
        ...

fn choose(flag: bool) -> int32 & {{Choice}}:
    if flag:
        return perform Choice.pick() + 10
    else:
        return 7

fn main() -> None:
    let flag: bool = {flag}
    let value: int32 = handle choose(flag):
        effect Choice.pick() => resume 2
    print(value)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == expected


@pytest.mark.parametrize(("flag", "expected"), [("true", "7\n"), ("false", "12\n")])
def test_native_conditional_perform_in_else_only(tmp_path: Path, flag: str, expected: str) -> None:
    result = run_program(
        tmp_path,
        f"""effect Choice:
    fn pick() -> int32:
        ...

fn choose(flag: bool) -> int32 & {{Choice}}:
    if flag:
        return 7
    else:
        return perform Choice.pick() + 10

fn main() -> None:
    let flag: bool = {flag}
    let value: int32 = handle choose(flag):
        effect Choice.pick() => resume 2
    print(value)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == expected


@pytest.mark.parametrize(("flag", "expected"), [("true", "11\n"), ("false", "22\n")])
def test_native_conditional_perform_in_both_branches(tmp_path: Path, flag: str, expected: str) -> None:
    result = run_program(
        tmp_path,
        f"""effect Choice:
    fn left() -> int32:
        ...
    fn right() -> int32:
        ...

fn choose(flag: bool) -> int32 & {{Choice}}:
    if flag:
        return perform Choice.left() + 10
    else:
        return perform Choice.right() + 20

fn main() -> None:
    let flag: bool = {flag}
    let value: int32 = handle choose(flag):
        effect Choice.left() => resume 1
        effect Choice.right() => resume 2
    print(value)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == expected


@pytest.mark.parametrize("action", ["resume None", "abort None"])
def test_native_direct_perform_supports_none_result(tmp_path: Path, action: str) -> None:
    result = run_program(
        tmp_path,
        f"""effect IO:
    fn write() -> None:
        ...

fn main() -> None:
    handle perform IO.write():
        effect IO.write() => {action}
    print('done')
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "done\n"


def test_native_direct_perform_matches_effect_aliases(tmp_path: Path) -> None:
    (tmp_path / "lib.sl").write_text("""effect IO:
    fn read() -> int32:
        ...

export IO
""")
    result = run_program(
        tmp_path,
        """from lib import IO as A, IO as B

fn main() -> None:
    let value: int32 = handle perform A.read():
        effect B.read() => resume 7
    print(value)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "7\n"


def test_native_perform_through_call_resumes_suffix(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    return perform Choice.pick() + 10

fn main() -> None:
    let value: int32 = handle choose():
        effect Choice.pick() => resume 2
    print(value)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "12\n"


def test_native_const_callable_alias_keeps_effect_handler(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    return perform Choice.pick() + 10

fn main() -> None:
    const operation: Callable[int32] & {Choice} = choose
    let value: int32 = handle operation():
        effect Choice.pick() => resume 2
    print(value)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "12\n"


@pytest.mark.parametrize(
    ("choice", "expected", "invoke"),
    [
        ("first\n", "12\n", "operation()"),
        ("second\n", "22\n", "operation()"),
        ("first\n", "12\n", "apply(operation)"),
        ("second\n", "22\n", "apply(operation)"),
        ("first\n", "17\n", "apply_plus(operation)"),
        ("second\n", "27\n", "apply_plus(operation)"),
        ("first\n", "17\n", "apply_bound(operation)"),
        ("second\n", "27\n", "apply_bound(operation)"),
        ("first\n", "22\n", "apply_with(with_amount, amount)"),
        ("second\n", "32\n", "apply_with(with_amount, amount)"),
    ],
)
def test_native_mutable_effectful_callable_dispatches_runtime_target(
    tmp_path: Path, choice: str, expected: str, invoke: str
) -> None:
    result = run_program(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    return perform Choice.pick() + 10

fn other() -> int32 & {Choice}:
    return perform Choice.pick() + 20

fn apply(callback: Callable[int32] & {Choice}) -> int32 & {Choice}:
    return callback()

fn apply_plus(callback: Callable[int32] & {Choice}) -> int32 & {Choice}:
    return callback() + 5

fn apply_bound(callback: Callable[int32] & {Choice}) -> int32 & {Choice}:
    let value: int32 = callback()
    return value + 5

fn choose_with(amount: int32) -> int32 & {Choice}:
    return perform Choice.pick() + amount + 10
fn other_with(amount: int32) -> int32 & {Choice}:
    return perform Choice.pick() + amount + 20
fn apply_with(callback: Callable[int32, int32] & {Choice}, amount: int32) -> int32 & {Choice}:
    return callback(amount) + 5

fn main() -> None:
    let operation: Callable[int32] & {Choice} = choose
    let with_amount: Callable[int32, int32] & {Choice} = choose_with
    let amount: int32 = 5
    if input() == 'second':
        operation := other
        with_amount := other_with
    let value: int32 = handle CALL_EXPRESSION:
        effect Choice.pick() => resume 2
    print(value)
""".replace("CALL_EXPRESSION", invoke),
        capture_native_output=True,
        input_data=choice,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == expected


def test_native_performed_argument_binds_across_function_call(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """effect Choice:
    fn pick(value: int32) -> int32:
        ...

fn choose() -> int32 & {Choice}:
    return perform Choice.pick(2) + 10

fn main() -> None:
    let total: int32 = handle choose():
        effect Choice.pick(value) => resume value + 1
    print(total)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "13\n"


def test_native_resumed_branch_reinstalls_handler_for_second_operation(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    let first: int32 = perform Choice.first()
    return first + perform Choice.second()

fn main() -> None:
    let value: int32 = handle choose():
        effect Choice.first() => resume 2
        effect Choice.second() => resume 7
    print(value)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "9\n"


def test_native_two_performs_in_expression_run_left_to_right(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    return perform Choice.first() + perform Choice.second()

fn main() -> None:
    let value: int32 = handle choose():
        effect Choice.first() => resume 2
        effect Choice.second() => resume 3
    print(value)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "5\n"


def test_native_second_perform_runs_once_per_clone(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    return perform Choice.first() + perform Choice.second()

fn main() -> None:
    let value: int32 = handle choose():
        effect Choice.first():
            let one: int32 = resume 1
            let two: int32 = resume 2
            return one + two
        effect Choice.second():
            print('second')
            return resume 10
    print(value)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "second\nsecond\n23\n"


def test_native_sequential_operations_can_complete_void_function(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """effect IO:
    fn first() -> int32:
        ...
    fn second(value: int32) -> None:
        ...

fn process() -> None & {IO}:
    let chosen: int32 = perform IO.first()
    perform IO.second(chosen)

fn main() -> None:
    handle process():
        effect IO.first() => resume 2
        effect IO.second(value):
            print(value)
            return resume None
    print('done')
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "2\ndone\n"


def test_native_sequential_string_operations_preserve_handler_arguments(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """effect IO:
    fn read(prompt: string) -> string:
        ...
    fn write(text: string) -> None:
        ...

fn greet() -> None & {IO}:
    let name: string = perform IO.read('name?')
    perform IO.write(`hello {name}`)

fn main() -> None:
    handle greet():
        effect IO.read(prompt):
            print(prompt)
            return resume 'mocked'
        effect IO.write(text):
            print(text)
            return resume None
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "name?\nhello mocked\n"


def test_native_perform_propagates_through_two_functions(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn inner() -> int32 & {Choice}:
    return perform Choice.pick()

fn outer() -> int32 & {Choice}:
    return inner() + 10

fn main() -> None:
    let value: int32 = handle outer():
        effect Choice.pick() => resume 2
    print(value)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "12\n"


def test_native_two_resumes_clone_function_locals(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    let before: int32 = 10
    return before + perform Choice.pick()

fn main() -> None:
    let total: int32 = handle choose():
        effect Choice.pick():
            let first: int32 = resume 1
            let second: int32 = resume 2
            return first + second
    print(total)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "23\n"


def test_native_multi_shot_mutations_do_not_leak_between_local_clones(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    let counter: int32 = 0
    let chosen: int32 = perform Choice.pick()
    counter := counter + 1
    return counter + chosen

fn main() -> None:
    let total: int32 = handle choose():
        effect Choice.pick():
            let first: int32 = resume 1
            let second: int32 = resume 2
            return first + second
    print(total)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "5\n"


def test_native_multi_shot_runs_prefix_once_and_suffix_per_resume(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    print('before')
    let choice: int32 = perform Choice.pick()
    print('after')
    return choice + 10

fn main() -> None:
    let total: int32 = handle choose():
        effect Choice.pick():
            let first: int32 = resume 1
            let second: int32 = resume 2
            return first + second
    print(total)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "before\nafter\nafter\n23\n"


def test_native_multi_shot_shares_managed_heap_aliases(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose(shared: list[int32]) -> int32 & {Choice}:
    let chosen: int32 = perform Choice.pick()
    shared.append(chosen)
    return shared.get(0) + chosen

fn main() -> None:
    let shared: list[int32] = []
    let total: int32 = handle choose(shared):
        effect Choice.pick():
            let first: int32 = resume 1
            let second: int32 = resume 2
            return first + second
    print(total)
    print(len(shared))
""",
        "5\n2\n",
    )


def test_native_multi_shot_retains_managed_local_for_each_clone(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> string & {Choice}:
    let prefix: string = 'owned'
    let chosen: int32 = perform Choice.pick()
    return `{prefix}:{chosen}`

fn main() -> None:
    let done: string = handle choose():
        effect Choice.pick():
            let first: string = resume 1
            let second: string = resume 2
            print(first)
            print(second)
            return 'done'
    print(done)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "owned:1\nowned:2\ndone\n"


def test_native_managed_capture_survives_clone_and_original_cleanup(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> string & {Choice}:
    let prefix: string = 'owned'
    try:
        let chosen: int32 = perform Choice.pick()
        return `{prefix}:{chosen}`
    finally:
        print(`cleanup {prefix}`)

fn main() -> None:
    let done: string = handle choose():
        effect Choice.pick():
            let first: string = resume 1
            let second: string = resume 2
            print(first)
            print(second)
            return 'done'
    print(done)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "cleanup owned\ncleanup owned\nowned:1\nowned:2\ncleanup owned\ndone\n"


def test_native_abort_after_completed_resume_cleans_original(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    try:
        return perform Choice.pick() + 10
    finally:
        print('cleanup')

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick():
            let first: int32 = resume 1
            abort 40
    print(result)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "cleanup\ncleanup\n40\n"


def test_native_abort_does_not_run_suspended_suffix(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """effect IO:
    fn read() -> string:
        ...

fn fail() -> string & {IO}:
    perform IO.read()
    print('unreachable')
    return 'unreachable'

fn main() -> None:
    let value: string = handle fail():
        effect IO.read() => abort 'fallback'
    print(value)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "fallback\n"


def test_two_resumes_each_run_finally_and_discard_original(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    try:
        return perform Choice.pick() + 10
    finally:
        print('cleanup')

fn main() -> None:
    let value: int32 = handle choose():
        effect Choice.pick():
            let first: int32 = resume 1
            let second: int32 = resume 2
            return first + second
    print(value)
""",
        capture_native_output=True,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout == "cleanup\ncleanup\ncleanup\n23\n"
