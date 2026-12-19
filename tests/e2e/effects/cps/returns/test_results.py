"""Value-typed continuations for non-int32 results."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan


pytestmark = [pytest.mark.e2e, E2E_SKIP]


def test_dynamic_multistage_boolean_result(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...
    fn decide() -> bool:
        ...

fn choose() -> bool & {Choice}:
    let picked: int32 = perform Choice.pick()
    let decision: bool = perform Choice.decide()
    return decision

fn factory(callback: Callable[bool] & {Choice}) -> (Callable[bool] & {Choice}):
    let alias: Callable[bool] & {Choice} = callback
    alias := choose
    return alias

fn main() -> None:
    let operation: Callable[bool] & {Choice} = factory(choose)
    let result: bool = handle operation():
        effect Choice.pick() => resume 2
        effect Choice.decide() => resume true
    print(result)
""",
        "true\n",
    )


def test_boolean_result_multishot_and_finally(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...
    fn decide() -> bool:
        ...

fn choose() -> bool & {Choice}:
    try:
        let picked: int32 = perform Choice.pick()
        return perform Choice.decide()
    finally:
        print('cleanup')

fn factory(callback: Callable[bool] & {Choice}) -> (Callable[bool] & {Choice}):
    let alias: Callable[bool] & {Choice} = callback
    alias := choose
    return alias

fn main() -> None:
    let operation: Callable[bool] & {Choice} = factory(choose)
    let result: bool = handle operation():
        effect Choice.pick():
            let left: bool = resume 1
            let right: bool = resume 2
            return left == right
        effect Choice.decide() => resume true
    print(result)
""",
        "cleanup\ncleanup\ncleanup\ncleanup\ncleanup\ntrue\n",
    )


def test_dynamic_multistage_string_result_is_owned(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...
    fn read() -> string:
        ...

fn choose() -> string & {Choice}:
    let picked: int32 = perform Choice.pick()
    let text: string = perform Choice.read()
    return text

fn factory(callback: Callable[string] & {Choice}) -> (Callable[string] & {Choice}):
    let alias: Callable[string] & {Choice} = callback
    alias := choose
    return alias

fn main() -> None:
    let operation: Callable[string] & {Choice} = factory(choose)
    let result: string = handle operation():
        effect Choice.pick() => resume 2
        effect Choice.read() => resume 'owned'
    print(result)
""",
        "owned\n",
    )


def test_dynamic_multistage_returns_performed_string(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...
    fn read() -> string:
        ...

fn choose() -> string & {Choice}:
    let picked: int32 = perform Choice.pick()
    return perform Choice.read()

fn factory(callback: Callable[string] & {Choice}) -> (Callable[string] & {Choice}):
    let alias: Callable[string] & {Choice} = callback
    alias := choose
    return alias

fn main() -> None:
    let operation: Callable[string] & {Choice} = factory(choose)
    let result: string = handle operation():
        effect Choice.pick() => resume 2
        effect Choice.read() => resume 'returned'
    print(result)
""",
        "returned\n",
    )


def test_dynamic_multistage_string_result_multishot(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...
    fn read() -> string:
        ...

fn choose() -> string & {Choice}:
    let picked: int32 = perform Choice.pick()
    let text: string = perform Choice.read()
    return text

fn factory(callback: Callable[string] & {Choice}) -> (Callable[string] & {Choice}):
    let alias: Callable[string] & {Choice} = callback
    alias := choose
    return alias

fn main() -> None:
    let operation: Callable[string] & {Choice} = factory(choose)
    let result: string = handle operation():
        effect Choice.pick():
            let left: string = resume 1
            let right: string = resume 2
            return left
        effect Choice.read() => resume 'x'
    print(result)
""",
        "x\n",
    )


def test_dynamic_multistage_none_result(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...
    fn log(value: int32) -> None:
        ...

fn greet() -> None & {Choice}:
    let picked: int32 = perform Choice.pick()
    perform Choice.log(picked)
    print(picked)

fn factory(callback: Callable[None] & {Choice}) -> (Callable[None] & {Choice}):
    let alias: Callable[None] & {Choice} = callback
    alias := greet
    return alias

fn main() -> None:
    let operation: Callable[None] & {Choice} = factory(greet)
    handle operation():
        effect Choice.pick() => resume 1
        effect Choice.log(value) => resume None
    print('done')
""",
        "1\ndone\n",
    )


def test_none_result_multishot_clones_each_stage(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...
    fn log(value: int32) -> None:
        ...

fn greet() -> None & {Choice}:
    let picked: int32 = perform Choice.pick()
    perform Choice.log(picked)
    print(picked)

fn factory(callback: Callable[None] & {Choice}) -> (Callable[None] & {Choice}):
    let alias: Callable[None] & {Choice} = callback
    alias := greet
    return alias

fn main() -> None:
    let operation: Callable[None] & {Choice} = factory(greet)
    handle operation():
        effect Choice.pick():
            resume 1
            resume 2
            return None
        effect Choice.log(value) => resume None
    print('done')
""",
        "1\n2\ndone\n",
    )


def test_dynamic_multistage_float64_result_multishot(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Measure:
    fn sample() -> float64:
        ...

fn choose() -> float64 & {Measure}:
    let first: float64 = perform Measure.sample()
    let second: float64 = perform Measure.sample()
    return first + second

fn factory(callback: Callable[float64] & {Measure}) -> (Callable[float64] & {Measure}):
    let alias: Callable[float64] & {Measure} = callback
    alias := choose
    return alias

fn main() -> None:
    let operation: Callable[float64] & {Measure} = factory(choose)
    let value: float64 = handle operation():
        effect Measure.sample():
            let first: float64 = resume float64(1.5)
            let second: float64 = resume float64(2.5)
            return first + second
    print(int32(value * float64(2.0)))
""",
        "32\n",
    )


def test_dynamic_multistage_binds_float64_operation_argument(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Measure:
    fn sample(value: float64) -> int32:
        ...

fn choose(amount: float64) -> int32 & {Measure}:
    let first: int32 = perform Measure.sample(amount)
    let second: int32 = perform Measure.sample(amount)
    return first + second

fn factory(callback: Callable[float64, int32] & {Measure}) -> (Callable[float64, int32] & {Measure}):
    let alias: Callable[float64, int32] & {Measure} = callback
    alias := choose
    return alias

fn main() -> None:
    let operation: Callable[float64, int32] & {Measure} = factory(choose)
    let result: int32 = handle operation(float64(1.5)):
        effect Measure.sample(value) => resume int32(value * float64(2.0))
    print(result)
""",
        "6\n",
    )


@pytest.mark.parametrize("kind", ["int64", "float32"])
def test_dynamic_multistage_scalar_result_types(tmp_path: Path, kind: str) -> None:
    run_with_asan(
        tmp_path,
        f"""effect Measure:
    fn sample() -> {kind}:
        ...

fn choose() -> {kind} & {{Measure}}:
    let first: {kind} = perform Measure.sample()
    let second: {kind} = perform Measure.sample()
    return first + second

fn factory(callback: Callable[{kind}] & {{Measure}}) -> (Callable[{kind}] & {{Measure}}):
    let alias: Callable[{kind}] & {{Measure}} = callback
    alias := choose
    return alias

fn main() -> None:
    let operation: Callable[{kind}] & {{Measure}} = factory(choose)
    let result: {kind} = handle operation():
        effect Measure.sample() => resume {kind}(2)
    print(int32(result))
""",
        "4\n",
    )


@pytest.mark.parametrize("kind", ["int64", "float32"])
def test_dynamic_multistage_scalar_operation_arguments(tmp_path: Path, kind: str) -> None:
    run_with_asan(
        tmp_path,
        f"""effect Measure:
    fn sample(value: {kind}) -> int32:
        ...

fn choose(amount: {kind}) -> int32 & {{Measure}}:
    let first: int32 = perform Measure.sample(amount)
    let second: int32 = perform Measure.sample(amount)
    return first + second

fn factory(callback: Callable[{kind}, int32] & {{Measure}}) -> (Callable[{kind}, int32] & {{Measure}}):
    let alias: Callable[{kind}, int32] & {{Measure}} = callback
    alias := choose
    return alias

fn main() -> None:
    let operation: Callable[{kind}, int32] & {{Measure}} = factory(choose)
    let result: int32 = handle operation({kind}(2)):
        effect Measure.sample(value) => resume int32(value)
    print(result)
""",
        "4\n",
    )


@pytest.mark.parametrize("kind", ["float64", "float32"])
def test_partial_handler_multishot_delegates_float64_result(tmp_path: Path, kind: str) -> None:
    run_with_asan(
        tmp_path,
        """effect Measure:
    fn first() -> float64:
        ...
    fn second() -> float64:
        ...

fn choose() -> float64 & {Measure}:
    let first: float64 = perform Measure.first()
    let second: float64 = perform Measure.second()
    return first + second

fn route(callback: Callable[float64] & {Measure}) -> float64 & {Measure}:
    return handle callback():
        effect Measure.first():
            let left: float64 = resume float64(1.0)
            let right: float64 = resume float64(2.0)
            return left + right

fn main() -> None:
    let result: float64 = handle route(choose):
        effect Measure.first() => resume float64(99.0)
        effect Measure.second() => resume float64(3.0)
    print(int32(result))
""".replace("float64", kind),
        "9\n",
    )


def test_partial_handler_multishot_delegates_owned_string_result(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> string:
        ...

fn choose() -> string & {Choice}:
    let first: int32 = perform Choice.first()
    let second: string = perform Choice.second()
    return second

fn route(callback: Callable[string] & {Choice}) -> string & {Choice}:
    return handle callback():
        effect Choice.first():
            let left: string = resume 1
            let right: string = resume 2
            return left

fn main() -> None:
    let result: string = handle route(choose):
        effect Choice.first() => resume 99
        effect Choice.second() => resume 'owned'
    print(result)
""",
        "owned\n",
    )


def test_nested_multishot_partial_handler_clones_owned_string_result(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> string:
        ...

fn choose() -> string & {Choice}:
    let first: int32 = perform Choice.first()
    let second: string = perform Choice.second()
    return second

fn route(callback: Callable[string] & {Choice}) -> string & {Choice}:
    return handle callback():
        effect Choice.first():
            let left: string = resume 1
            let right: string = resume 2
            return left

fn main() -> None:
    let result: string = handle route(choose):
        effect Choice.first() => resume 99
        effect Choice.second():
            let left: string = resume 'one'
            let right: string = resume 'two'
            return left
    print(result)
""",
        "one\n",
    )


def test_dynamic_multistage_class_result_is_owned(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

class Box:
    value: int32 = 5

fn make() -> Box:
    return Box()

fn choose() -> Box & {Choice}:
    let first: int32 = perform Choice.pick()
    let second: int32 = perform Choice.pick()
    return make()

fn factory(callback: Callable[Box] & {Choice}) -> (Callable[Box] & {Choice}):
    let alias: Callable[Box] & {Choice} = callback
    alias := choose
    return alias

fn main() -> None:
    let operation: Callable[Box] & {Choice} = factory(choose)
    let result: Box = handle operation():
        effect Choice.pick() => resume 1
    print(result.value)
""",
        "5\n",
    )


def test_dynamic_multistage_borrowed_class_result_is_retained(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

class Box:
    value: int32 = 5

fn choose(receiver: Box) -> Box & {Choice}:
    let first: int32 = perform Choice.pick()
    let second: int32 = perform Choice.pick()
    return receiver

fn main() -> None:
    let receiver: Box = Box()
    let result: Box = handle choose(receiver):
        effect Choice.pick() => resume 1
    print(result.value)
    print(receiver.value)
""",
        "5\n5\n",
    )


def test_multistage_class_result_multishot_keeps_each_clone_owned(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

class Box:
    value: int32 = 5

fn choose(receiver: Box) -> Box & {Choice}:
    let first: int32 = perform Choice.pick()
    let second: int32 = perform Choice.pick()
    return receiver

fn main() -> None:
    let receiver: Box = Box()
    let result: Box = handle choose(receiver):
        effect Choice.pick():
            let first: Box = resume 1
            let second: Box = resume 2
            return first
    print(result.value)
    print(receiver.value)
""",
        "5\n5\n",
    )


def test_partial_handler_keeps_class_result_owned_across_resumes(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...

class Box:
    value: int32 = 5

fn choose(receiver: Box) -> Box & {Choice}:
    let first: int32 = perform Choice.first()
    let second: int32 = perform Choice.second()
    return receiver

fn route(callback: Callable[Box, Box] & {Choice}, receiver: Box) -> Box & {Choice}:
    return handle callback(receiver):
        effect Choice.first():
            let left: Box = resume 1
            let right: Box = resume 2
            return left

fn main() -> None:
    let receiver: Box = Box()
    let result: Box = handle route(choose, receiver):
        effect Choice.first() => resume 99
        effect Choice.second():
            let first: Box = resume 3
            let second: Box = resume 4
            return first
    receiver := Box()
    print(result.value)
    print(receiver.value)
""",
        "5\n5\n",
    )


@pytest.mark.parametrize(
    ("clause", "expected"),
    [
        ("effect Choice.make() => resume Box()", "6\n"),
        (
            "effect Choice.make():\n            let first: int32 = resume Box()\n            let second: int32 = resume Box()\n            return first + second",
            "12\n",
        ),
    ],
)
def test_multistage_class_operation_result_releases_owned_local(tmp_path: Path, clause: str, expected: str) -> None:
    run_with_asan(
        tmp_path,
        """class Box:
    value: int32 = 5

effect Choice:
    fn make() -> Box:
        ...
    fn pick() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    let box: Box = perform Choice.make()
    let picked: int32 = perform Choice.pick()
    return box.value + picked

fn main() -> None:
    let result: int32 = handle choose():
        CLAUSE
        effect Choice.pick() => resume 1
    print(result)
""".replace("CLAUSE", clause),
        expected,
    )


def test_multistage_class_operation_arguments_preserve_owner(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """class Box:
    value: int32 = 5

effect Choice:
    fn size(box: Box) -> int32:
        ...

fn choose(box: Box) -> int32 & {Choice}:
    let first: int32 = perform Choice.size(box)
    let second: int32 = perform Choice.size(box)
    return first + second

fn main() -> None:
    let box: Box = Box()
    let result: int32 = handle choose(box):
        effect Choice.size(item) => resume item.value
    print(result)
    print(box.value)
""",
        "10\n5\n",
    )


def test_multistage_result_retains_managed_error_payload(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose(label: string) -> Result[int32, string] & {Choice}:
    let error: Result[int32, string] = Err(label)
    let first: int32 = perform Choice.pick()
    let second: int32 = perform Choice.pick()
    return error

fn main() -> None:
    let label: string = 'owned'
    let result: Result[int32, string] = handle choose(label):
        effect Choice.pick() => resume 1
    match result:
        Err(message) => print(message)
        _ => print('unexpected')
    print(label)
""",
        "owned\nowned\n",
    )


def test_multistage_constructs_owned_class_from_resumed_values(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

class Box:
    value: int32

    fn new(value: int32):
        self.value = value

fn choose() -> Box & {Choice}:
    let first: int32 = perform Choice.pick()
    let second: int32 = perform Choice.pick()
    return Box(first + second)

fn factory(callback: Callable[Box] & {Choice}) -> (Callable[Box] & {Choice}):
    let alias: Callable[Box] & {Choice} = callback
    alias := choose
    return alias

fn main() -> None:
    let operation: Callable[Box] & {Choice} = factory(choose)
    let result: Box = handle operation():
        effect Choice.pick() => resume 2
    print(result.value)
""",
        "4\n",
    )


def test_dynamic_multistage_result_value(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> Result[int32, PipelineError] & {Choice}:
    let first: int32 = perform Choice.pick()
    let second: int32 = perform Choice.pick()
    return Ok(first + second)

fn factory(callback: Callable[Result[int32, PipelineError]] & {Choice}) -> (Callable[Result[int32, PipelineError]] & {Choice}):
    let alias: Callable[Result[int32, PipelineError]] & {Choice} = callback
    alias := choose
    return alias

fn main() -> None:
    let operation: Callable[Result[int32, PipelineError]] & {Choice} = factory(choose)
    let result: Result[int32, PipelineError] = handle operation():
        effect Choice.pick() => resume 2
    match result:
        Ok(value) => print(value)
        _ => print(0)
""",
        "4\n",
    )


@pytest.mark.parametrize(("answer", "expected"), [("2", "true\n"), ("-1", "false\n")])
def test_boolean_result_compares_resumed_operation(tmp_path: Path, answer: str, expected: str) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> bool & {Choice}:
    return perform Choice.pick() > 0

fn factory(callback: Callable[bool] & {Choice}) -> (Callable[bool] & {Choice}):
    let alias: Callable[bool] & {Choice} = callback
    alias := choose
    return alias

fn main() -> None:
    let operation: Callable[bool] & {Choice} = factory(choose)
    let result: bool = handle operation():
        effect Choice.pick() => resume ANSWER
    print(result)
""".replace("ANSWER", answer),
        expected,
    )


def test_handle_piped_perform_returns_boolean(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn main() -> None:
    let result: bool = handle (perform Choice.pick() |> _ > 0):
        effect Choice.pick() => resume 2
    print(result)
""",
        "true\n",
    )


def test_handle_piped_perform_passes_value_to_pure_call(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn add(value: int32, extra: int32) -> int32:
    return value + extra

fn main() -> None:
    let result: int32 = handle (perform Choice.pick() |> add(10)):
        effect Choice.pick() => resume 2
    print(result)
""",
        "12\n",
    )


def test_effectful_function_pipes_perform_into_pure_call(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn add(value: int32, extra: int32) -> int32:
    return value + extra

fn choose() -> int32 & {Choice}:
    return perform Choice.pick() |> add(10)

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick() => resume 2
    print(result)
""",
        "12\n",
    )


@pytest.mark.parametrize(("default", "expected"), [("helper()", "3\n"), ("prefix() + helper()", "prefix\n13\n")])
def test_omitted_default_calls_effectful_helper_under_handler(tmp_path: Path, default: str, expected: str) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn helper() -> int32 & {Choice}:
    return perform Choice.pick()

fn prefix() -> int32:
    print('prefix')
    return 10

fn use(value: int32 = DEFAULT) -> int32:
    return value + 1

fn main() -> None:
    let result: int32 = handle use():
        effect Choice.pick() => resume 2
    print(result)
""".replace("DEFAULT", default),
        expected,
    )
