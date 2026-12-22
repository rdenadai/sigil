"""Call-time default effects in CPS computations."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_program, run_with_asan


pytestmark = [pytest.mark.e2e, E2E_SKIP]


def test_suspending_default_calls_prior_callable_parameter(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: defaults can call earlier callable parameters.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick(value: int32) -> int32:
        ...

fn outer(callback: Callable[int32, int32], value: int32 = perform Choice.pick(callback(8))) -> int32:
    return value

fn main() -> None:
    let result: int32 = handle outer(lambda seed: int32 -> int32 => seed):
        effect Choice.pick(value) => resume value
    print(result)
""",
        "8\n",
    )


def test_suspending_default_ignores_shadowed_lambda_capture(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: lambda parameters are not caller captures.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn apply(callback: Callable[int32, int32]) -> int32:
    return callback(8)

fn add(first: int32, second: int32 = perform Choice.pick()) -> int32:
    return first + second

fn main() -> None:
    let value: complex = complex(1.0, 2.0)
    let result: int32 = handle add(apply(lambda value: int32 -> int32 => value)):
        effect Choice.pick() => resume 42
    print(result)
""",
        "50\n",
    )


def test_suspending_default_preserves_shadowed_lambda_parameter(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: nested lambdas keep their own bindings.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick(value: int32) -> int32:
        ...

fn apply(callback: Callable[int32, int32]) -> int32:
    return callback(8)

fn outer(seed: int32, value: int32 = perform Choice.pick(apply(lambda seed: int32 -> int32 => seed))) -> int32:
    return value

fn main() -> None:
    let result: int32 = handle outer(7):
        effect Choice.pick(value) => resume value
    print(result)
""",
        "8\n",
    )


def test_suspending_argument_with_blocking_default(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: blocking defaults do not suspend.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn use(value: int32, ignored: string = input()) -> int32:
    return value

fn main() -> None:
    let result: int32 = handle use(value=perform Choice.pick()):
        effect Choice.pick() => resume 7
    print(result)
""",
        "7\n",
        input_data="owned\n",
    )


def test_explicit_suspending_argument_skips_effectful_default(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: supplied arguments do not evaluate defaults.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn use(value: int32 = perform Choice.pick()) -> int32:
    return value

fn main() -> None:
    let result: int32 = handle use(value=perform Choice.pick()):
        effect Choice.pick() => resume 7
    print(result)
""",
        "7\n",
    )


def test_suspending_default_does_not_capture_member_name(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: member names are not local captures.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

class Box:
    value: int32 = 7

fn add(first: int32, second: int32 = perform Choice.pick()) -> int32:
    return first + second

fn main() -> None:
    let box: Box = Box()
    let value: complex = complex(1.0, 2.0)
    let result: int32 = handle add(box.value):
        effect Choice.pick() => resume 42
    print(result)
""",
        "49\n",
    )


def test_nested_suspending_default_preserves_inner_parameter_scope(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: nested defaults use their own parameters.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick(value: int32) -> int32:
        ...

fn inner(seed: int32, value: int32 = seed) -> int32:
    return value

fn outer(seed: int32, value: int32 = perform Choice.pick(inner(seed + 1))) -> int32:
    return value

fn main() -> None:
    let result: int32 = handle outer(7):
        effect Choice.pick(value) => resume value
    print(result)
""",
        "8\n",
    )


def test_suspending_default_captures_explicit_argument_receiver(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: explicit arguments retain caller receivers.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

class Box:
    value: int32 = 7

fn add(first: int32, second: int32 = perform Choice.pick()) -> int32:
    return first + second

fn main() -> None:
    let box: Box = Box()
    let result: int32 = handle add(box.value):
        effect Choice.pick() => resume 42
    print(result)
""",
        "49\n",
    )


def test_suspending_named_argument(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: named arguments can suspend.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn use(value: int32) -> int32:
    return value

fn main() -> None:
    let result: int32 = handle use(value=perform Choice.pick()):
        effect Choice.pick() => resume 7
    print(result)
""",
        "7\n",
    )


@pytest.mark.parametrize("expression", ["perform Choice.pick()", "read()"])
def test_default_handles_its_own_effect(tmp_path: Path, expression: str) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn read() -> int32 & {Choice}:
    return perform Choice.pick()

fn choose(value: int32 = handle EXPRESSION:
    effect Choice.pick() => resume 2
) -> int32:
    return value

fn main() -> None:
    print(choose())
""".replace("EXPRESSION", expression),
        "2\n",
    )


@pytest.mark.parametrize("argument", ["7", "seed"])
def test_direct_suspending_default_uses_prior_parameter(tmp_path: Path, argument: str) -> None:
    # docs/examples/04-expert/20-effects.sl: defaults see earlier callee parameters.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick(value: int32) -> int32:
        ...

fn choose(seed: int32, value: int32 = perform Choice.pick(seed)) -> int32:
    return value

fn main() -> None:
    let seed: int32 = 7
    let result: int32 = handle choose(seed=ARGUMENT):
        effect Choice.pick(value) => resume value
    print(result)
""".replace("ARGUMENT", argument),
        "7\n",
    )


def test_generic_call_suspending_default_uses_specialized_signature(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: default wrappers retain concrete type arguments.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick(value: int32) -> int32:
        ...

fn choose[T](item: T, seed: int32, value: int32 = perform Choice.pick(seed)) -> T:
    print(value)
    return item

fn main() -> None:
    let label: string = input()
    let result: string = handle choose[string](label, 7):
        effect Choice.pick(value) => resume value
    print(result)
""",
        "7\nowned\n",
        input_data="owned\n",
    )


def test_omitted_default_propagates_through_effectful_caller(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn use(value: int32 = perform Choice.pick()) -> int32:
    return value + 1

fn caller() -> int32 & {Choice}:
    return use()

fn main() -> None:
    let result: int32 = handle caller():
        effect Choice.pick() => resume 2
    print(result)
""",
        "3\n",
    )


def test_omitted_default_preserves_pure_prefix_across_multishot(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn prefix() -> int32:
    print('prefix')
    return 10

fn use(value: int32 = perform Choice.pick()) -> int32:
    return value + 1

fn caller() -> int32 & {Choice}:
    return prefix() + use()

fn main() -> None:
    let result: int32 = handle caller():
        effect Choice.pick():
            let first: int32 = resume 1
            let second: int32 = resume 2
            return first + second
    print(result)
""",
        "prefix\n25\n",
    )


def test_managed_omitted_default_returns_owned_result(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect IO:
    fn read() -> string:
        ...

fn ask(text: string = perform IO.read()) -> string:
    return text

fn main() -> None:
    let result: string = handle ask():
        effect IO.read() => resume 'safe'
    print(result)
""",
        "safe\n",
    )


def test_omitted_default_resumes_each_clone_independently(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn use(value: int32 = perform Choice.pick()) -> int32:
    return value + 1

fn main() -> None:
    let result: int32 = handle use():
        effect Choice.pick():
            let first: int32 = resume 1
            let second: int32 = resume 2
            return first + second
    print(result)
""",
        "5\n",
    )


def test_omitted_default_captures_supplied_prefix_once(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn prefix() -> int32:
    print('prefix')
    return 10

fn add(left: int32, right: int32 = perform Choice.pick()) -> int32:
    return left + right

fn main() -> None:
    let result: int32 = handle add(prefix()):
        effect Choice.pick():
            let first: int32 = resume 1
            let second: int32 = resume 2
            return first + second
    print(result)
""",
        "prefix\n23\n",
    )


def test_omitted_default_retains_supplied_managed_argument(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn use(label: string, value: int32 = perform Choice.pick()) -> int32:
    return int32(len(label)) + value

fn main() -> None:
    let result: int32 = handle use('owned'):
        effect Choice.pick():
            let first: int32 = resume 1
            let second: int32 = resume 2
            return first + second
    print(result)
""",
        "13\n",
    )


def test_multiple_omitted_defaults_resume_in_parameter_order(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn use(first: int32 = perform Choice.pick(), second: int32 = perform Choice.pick()) -> int32:
    return first + second

fn main() -> None:
    let result: int32 = handle use():
        effect Choice.pick() => resume 2
    print(result)
""",
        "4\n",
    )


def test_named_argument_runs_before_omitted_default(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn prefix() -> int32:
    print('prefix')
    return 5

fn use(first: int32 = perform Choice.pick(), second: int32 = 4) -> int32:
    return first + second

fn main() -> None:
    let result: int32 = handle use(second=prefix()):
        effect Choice.pick():
            print('pick')
            return resume 2
    print(result)
""",
        "prefix\npick\n7\n",
    )


@pytest.mark.parametrize("effect_name", ["IO", "RemoteIO"])
def test_imported_omitted_default_runs_under_caller_handler(tmp_path: Path, effect_name: str) -> None:
    (tmp_path / "lib.sl").write_text("""effect IO:
    fn read() -> string:
        ...

export IO

export fn ask(text: string = perform IO.read()) -> string:
    return text
""")
    result = run_program(
        tmp_path,
        f"""from lib import IO{" as RemoteIO" if effect_name == "RemoteIO" else ""}, ask

fn main() -> None:
    let result: string = handle ask():
        effect {effect_name}.read() => resume 'safe'
    print(result)
""",
        capture_native_output=True,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == "safe\n"


def test_imported_homonymous_effects_route_to_their_own_handlers(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: effect identity crosses modules.
    for module in ("left", "right"):
        (tmp_path / f"{module}.sl").write_text("""effect IO:
    fn read() -> int32:
        ...

export IO
export fn ask() -> int32 & {IO}:
    return perform IO.read()
""")
    result = run_program(
        tmp_path,
        """from left import IO as LeftIO, ask as left_ask
from right import IO as RightIO, ask as right_ask

fn main() -> None:
    let left: int32 = handle left_ask():
        effect LeftIO.read() => resume 1
    let right: int32 = handle right_ask():
        effect RightIO.read() => resume 2
    print(left)
    print(right)
""",
        capture_native_output=True,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == "1\n2\n"


def test_module_qualified_effectful_function_resumes(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: handlers route imported calls.
    (tmp_path / "lib.sl").write_text("""effect Choice:
    fn pick() -> int32:
        ...

export Choice
export fn choose() -> int32 & {Choice}:
    return perform Choice.pick()
""")
    result = run_program(
        tmp_path,
        """import lib
from lib import Choice

fn main() -> None:
    let result: int32 = handle lib.choose():
        effect Choice.pick() => resume 7
    print(result)
""",
        capture_native_output=True,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == "7\n"


def test_record_default_perform_suspends_before_construction(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

record Answer:
    value: int32 = perform Choice.pick()

fn main() -> None:
    let answer: Answer = handle Answer {}:
        effect Choice.pick() => resume 7
    print(answer.value)
""",
        "7\n",
    )


def test_record_managed_default_multishot_owns_each_clone(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> string:
        ...

record Answer:
    label: string = perform Choice.pick()

fn main() -> None:
    let answer: Answer = handle Answer {}:
        effect Choice.pick():
            let first: Answer = resume 'one'
            let second: Answer = resume 'two'
            print(first.label)
            print(second.label)
            return first
    print(answer.label)
""",
        "one\ntwo\none\n",
    )


def test_generic_record_default_perform_preserves_supplied_managed_field(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

record Box[T]:
    value: T
    bonus: int32 = perform Choice.pick()

fn main() -> None:
    let box: Box[string] = handle Box[string] { value: 'safe' }:
        effect Choice.pick() => resume 2
    print(box.value)
    print(box.bonus)
""",
        "safe\n2\n",
    )


def test_nested_record_default_perform_propagates_to_outer_constructor(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

record Inner:
    value: int32 = perform Choice.pick()

record Outer:
    inner: Inner = Inner {}

fn main() -> None:
    let result: Outer = handle Outer {}:
        effect Choice.pick() => resume 7
    print(result.inner.value)
""",
        "7\n",
    )


def test_nested_record_managed_default_is_owned_across_multishot(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> string:
        ...

record Inner:
    label: string = perform Choice.pick()

record Outer:
    inner: Inner = Inner {}

fn main() -> None:
    let result: Outer = handle Outer {}:
        effect Choice.pick():
            let first: Outer = resume 'one'
            let second: Outer = resume 'two'
            print(first.inner.label)
            return second
    print(result.inner.label)
""",
        "one\ntwo\n",
    )


def test_record_default_effect_propagates_through_function(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

record Answer:
    value: int32 = perform Choice.pick()

fn make() -> Answer & {Choice}:
    return Answer {}

fn main() -> None:
    let result: Answer = handle make():
        effect Choice.pick() => resume 7
    print(result.value)
""",
        "7\n",
    )


def test_nested_record_default_effect_propagates_through_function(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

record Inner:
    value: int32 = perform Choice.pick()

record Outer:
    inner: Inner = Inner {}

fn make() -> Outer & {Choice}:
    return Outer {}

fn main() -> None:
    let result: Outer = handle make():
        effect Choice.pick() => resume 7
    print(result.inner.value)
""",
        "7\n",
    )


def test_pure_nested_record_is_built_before_effectful_sibling_default(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

record Inner:
    value: int32 = 3

record Outer:
    inner: Inner = Inner {}
    chosen: int32 = perform Choice.pick()

fn main() -> None:
    let result: Outer = handle Outer {}:
        effect Choice.pick() => resume 7
    print(result.inner.value + result.chosen)
""",
        "10\n",
    )


def test_nested_binary_stages_both_performs_without_repeating_prefix(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn prefix() -> int32:
    print('prefix')
    return 10

fn choose() -> int32 & {Choice}:
    return (prefix() + perform Choice.pick()) + perform Choice.pick()

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick():
            let first: int32 = resume 1
            let second: int32 = resume 2
            return first + second
    print(result)
""",
        "prefix\n52\n",
    )


def test_nested_call_argument_stages_two_performs_in_order(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn prefix() -> int32:
    print('prefix')
    return 10

fn add(first: int32, second: int32) -> int32:
    return first + second

fn choose() -> int32 & {Choice}:
    return add(perform Choice.pick(), prefix() + perform Choice.pick())

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick():
            let first: int32 = resume 1
            let second: int32 = resume 2
            return first + second
    print(result)
""",
        "prefix\nprefix\n52\n",
    )


def test_handle_composed_perform_expression_resumes_suffix(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn main() -> None:
    let value: int32 = handle (perform Choice.pick() + 10):
        effect Choice.pick() => resume 2
    print(value)
""",
        "12\n",
    )


def test_composed_handle_captures_local_for_multishot(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn main() -> None:
    let delta: int32 = 10
    let value: int32 = handle delta + perform Choice.pick():
        effect Choice.pick():
            let first: int32 = resume 1
            let second: int32 = resume 2
            return first + second
    print(value)
""",
        "23\n",
    )


def test_composed_handle_retains_managed_local_across_clones(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn main() -> None:
    let label: string = 'owned'
    let value: int32 = handle int32(len(label)) + perform Choice.pick():
        effect Choice.pick():
            let first: int32 = resume 1
            let second: int32 = resume 2
            return first + second
    print(value)
    print(label)
""",
        "13\nowned\n",
    )


def test_composed_handle_captures_class_member_receiver(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

class Box:
    value: int32 = 10

fn main() -> None:
    let box: Box = Box()
    let value: int32 = handle box.value + perform Choice.pick():
        effect Choice.pick() => resume 1
    print(value)
    print(box.value)
""",
        "11\n10\n",
    )


def test_handle_pure_call_with_nested_effectful_argument(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn use(value: int32) -> int32:
    return value + 10

fn main() -> None:
    let delta: int32 = 1
    let result: int32 = handle use(perform Choice.pick() + delta):
        effect Choice.pick() => resume 2
    print(result)
""",
        "13\n",
    )


def test_handle_cast_of_performed_float(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Measure:
    fn sample() -> float64:
        ...

fn main() -> None:
    let result: int32 = handle int32(perform Measure.sample()):
        effect Measure.sample() => resume float64(2.5)
    print(result)
""",
        "2\n",
    )


def test_handle_unary_condition_after_perform(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn ready() -> bool:
        ...

fn main() -> None:
    let result: bool = handle not perform Choice.ready():
        effect Choice.ready() => resume true
    print(result)
""",
        "false\n",
    )


def test_handle_ternary_condition_can_suspend(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn ready() -> bool:
        ...

fn main() -> None:
    let result: int32 = handle (perform Choice.ready() ? 7 : 9):
        effect Choice.ready() => resume true
    print(result)
""",
        "7\n",
    )


@pytest.mark.parametrize(("condition", "expected"), [("true", "2\n"), ("false", "9\n")])
def test_handle_ternary_performs_only_selected_branch(tmp_path: Path, condition: str, expected: str) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn main() -> None:
    let result: int32 = handle (CONDITION ? perform Choice.pick() : 9):
        effect Choice.pick() => resume 2
    print(result)
""".replace("CONDITION", condition),
        expected,
    )


def test_handle_ternary_effectful_condition_call(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn ready() -> bool:
        ...

fn condition() -> bool & {Choice}:
    return perform Choice.ready()

fn main() -> None:
    let result: int32 = handle (condition() ? 7 : 9):
        effect Choice.ready() => resume true
    print(result)
""",
        "7\n",
    )


def test_c3_constructor_evaluates_each_omitted_effectful_default_once(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...

class Root:
    value: int32 = 0

    fn new(root: int32 = perform Choice.second()):
        self.value := root

class Base(Root):
    fn new(base: int32 = perform Choice.first()) & {Choice}:
        super()
        self.value := base + self.value

class Child(Base):
    fn new() & {Choice}:
        super()

fn main() -> None:
    let child: Child = handle Child():
        effect Choice.first():
            print('first')
            return resume 1
        effect Choice.second():
            print('second')
            return resume 2
    print(child.value)
""",
        "first\nsecond\n3\n",
    )


def test_c3_defaults_with_same_parameter_name_keep_owner_values(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...

class Root:
    value: int32 = 0

    fn new(value: int32 = perform Choice.second()):
        self.value := value

class Base(Root):
    fn new(value: int32 = perform Choice.first()) & {Choice}:
        super()
        self.value := self.value + value

class Child(Base):
    fn new() & {Choice}:
        super()

fn main() -> None:
    let child: Child = handle Child():
        effect Choice.first() => resume 1
        effect Choice.second() => resume 2
    print(child.value)
""",
        "3\n",
    )


def test_c3_explicit_super_argument_skips_effectful_default(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...

class Root:
    value: int32 = 0

    fn new(value: int32 = perform Choice.second()):
        self.value := value

class Base(Root):
    fn new(base: int32 = perform Choice.first()) & {Choice}:
        super(value=base + 1)
        self.value := self.value + base

class Child(Base):
    fn new() & {Choice}:
        super()

fn main() -> None:
    let child: Child = handle Child():
        effect Choice.first() => resume 1
        effect Choice.second():
            print('second')
            return resume 99
    print(child.value)
""",
        "3\n",
    )


def test_generic_constructor_initializes_type_parameter_field_across_resume(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

class Box[T]:
    value: T
    picked: int32 = 0

    fn new(value: T) & {Choice}:
        self.value = value
        self.picked := perform Choice.pick()

fn main() -> None:
    let box: Box[string] = handle Box[string]('owned'):
        effect Choice.pick():
            let first: Box[string] = resume 7
            let second: Box[string] = resume 8
            print(first.value)
            print(second.value)
            return first
    print(box.value)
    print(box.picked)
""",
        "owned\nowned\nowned\n8\n",
    )


def test_handle_tuple_literal_with_multishot_perform(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn prefix() -> int32:
    print('prefix')
    return 10

fn total(values: tuple[int32, int32]) -> int32:
    return match values:
        (10, right) => 10 + right
        _ => 0

fn main() -> None:
    let values: tuple[int32, int32] = handle (prefix(), perform Choice.pick()):
        effect Choice.pick():
            let first: tuple[int32, int32] = resume 1
            let second: tuple[int32, int32] = resume 2
            print(total(first))
            print(total(second))
            return first
    print(total(values))
""",
        "prefix\n11\n12\n11\n",
    )


def test_handle_tuple_literal_retains_managed_elements_per_clone(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn read() -> string:
        ...

fn second(values: tuple[string, string]) -> string:
    return match values:
        ('owned', text) => text
        _ => 'missing'

fn main() -> None:
    let values: tuple[string, string] = handle ('owned', perform Choice.read()):
        effect Choice.read():
            let first: tuple[string, string] = resume 'one'
            let later: tuple[string, string] = resume 'two'
            print(second(later))
            return first
    print(second(values))
""",
        "two\none\n",
    )
