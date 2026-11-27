"""Generic protocol values crossing effect continuations."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan


pytestmark = [pytest.mark.e2e, E2E_SKIP]


def test_protocol_omitted_blocking_default_runs_at_call(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: protocol defaults retain their own effects.
    run_with_asan(
        tmp_path,
        """protocol Reader:
    fn read(self, text: string = input()) -> string:
        ...

class Worker:
    fn read(self, text: string) -> string:
        return text

fn main() -> None:
    let reader: Reader = Worker()
    let first: string = reader.read()
    let second: string = reader.read('explicit')
    print(first)
    print(second)
""",
        "owned\nexplicit\n",
        input_data="owned\n",
    )


def test_protocol_omitted_effectful_default_suspends(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: omitted protocol defaults can suspend.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

protocol Reader:
    fn read(self, value: int32 = perform Choice.pick()) -> int32:
        ...

class Worker:
    fn read(self, value: int32) -> int32:
        return value + 1

fn choose(reader: Reader) -> int32 & {Choice}:
    return reader.read()

fn main() -> None:
    let reader: Reader = Worker()
    let result: int32 = handle choose(reader):
        effect Choice.pick():
            let first: int32 = resume 7
            let second: int32 = resume 8
            return first + second
    print(result)
""",
        "17\n",
    )


def test_bounded_protocol_suspending_default(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: bounded protocol defaults can suspend.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick(value: int32) -> int32:
        ...

protocol Merge:
    fn merge(self, first: int32, second: int32 = perform Choice.pick(first)) -> int32:
        ...

class Adder:
    fn merge(self, first: int32, second: int32) -> int32:
        return first + second

fn choose[U: Merge](value: U) -> int32 & {Choice}:
    return value.merge(42)

fn main() -> None:
    let n: int32 = handle choose[Adder](Adder()):
        effect Choice.pick(value) => resume value + 1
    print(n)
""",
        "85\n",
    )


@pytest.mark.parametrize(
    ("parameter", "receiver", "call"),
    [
        ("", "Merge[int32]", "choose(Adder())"),
        ("[U: Merge[int32]]", "U", "choose[Adder](Adder())"),
    ],
)
def test_specialized_protocol_suspending_generic_default(
    tmp_path: Path, parameter: str, receiver: str, call: str
) -> None:
    # docs/examples/04-expert/20-effects.sl: specialize generic default calls before suspension.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn tick() -> None:
        ...

fn pick[T](first: T) -> T & {Choice}:
    perform Choice.tick()
    return first

protocol Merge[T]:
    fn merge(self, first: T, second: T = pick[T](first)) -> T:
        ...

class Adder:
    fn merge(self, first: int32, second: int32) -> int32:
        return first + second

fn choosePARAM(value: RECEIVER) -> int32 & {Choice}:
    return value.merge(42)

fn main() -> None:
    let result: int32 = handle CALL:
        effect Choice.tick() => resume None
    print(result)
""".replace("PARAM", parameter)
        .replace("RECEIVER", receiver)
        .replace("CALL", call),
        "84\n",
    )


def test_generic_caller_specializes_suspending_protocol_default(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: generic caller specializes default callees.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn tick() -> None:
        ...

fn pick[T](first: T) -> T & {Choice}:
    perform Choice.tick()
    return first

protocol Merge[T]:
    fn merge(self, first: T, second: T = pick[T](first)) -> T:
        ...

class Adder:
    fn merge(self, first: int32, second: int32) -> int32:
        return first + second

fn choose[V](value: Merge[V], first: V) -> V & {Choice}:
    return value.merge(first)

fn main() -> None:
    let result: int32 = handle choose[int32](Adder(), 42):
        effect Choice.tick() => resume None
    print(result)
""",
        "84\n",
    )


@pytest.mark.parametrize(
    ("parameters", "receiver", "call"),
    [("", "Merge[int32]", "choose(Adder())"), ("[U: Merge[int32]]", "U", "choose[Adder](Adder())")],
)
def test_pure_protocol_generic_default(tmp_path: Path, parameters: str, receiver: str, call: str) -> None:
    # docs/examples/04-expert/20-effects.sl: pure defaults use specialized types too.
    run_with_asan(
        tmp_path,
        """fn pick[T](first: T) -> T:
    return first

protocol Merge[T]:
    fn merge(self, first: T, second: T = pick[T](first)) -> T:
        ...

class Adder:
    fn merge(self, first: int32, second: int32) -> int32:
        return first + second

fn choosePARAMETERS(value: RECEIVER) -> int32:
    return value.merge(42)

fn main() -> None:
    print(CALL)
""".replace("PARAMETERS", parameters)
        .replace("RECEIVER", receiver)
        .replace("CALL", call),
        "84\n",
    )


def test_nested_defaults_keep_lexical_bindings(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: nested calls preserve lexical defaults.
    run_with_asan(
        tmp_path,
        """const shared: int32 = 7

fn inner(value: int32 = shared) -> int32:
    return value

fn outer(shared: int32, result: int32 = inner()) -> int32:
    return result

fn combine(first: int32, second: int32) -> int32:
    return first * 10 + second

fn other(first: int32, value: int32 = combine(1, first)) -> int32:
    return value

fn main() -> None:
    print(outer(42))
    print(other(4))
""",
        "7\n14\n",
    )


@pytest.mark.parametrize("local", ["let preferred: Callable[int32] = other", "let preferred: int32 = 42"])
def test_default_call_uses_declared_function_not_caller_local(tmp_path: Path, local: str) -> None:
    # docs/examples/04-expert/20-effects.sl: defaults keep declaration bindings.
    run_with_asan(
        tmp_path,
        """fn preferred() -> int32:
    return 7

fn other() -> int32:
    return 42

fn capture(value: int32 = preferred()) -> int32:
    return value

fn main() -> None:
    LOCAL
    print(capture())
""".replace("LOCAL", local),
        "7\n",
    )


def test_later_named_parameter_does_not_shadow_default_global(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: later parameters are not in scope.
    run_with_asan(
        tmp_path,
        """const shared: int32 = 7

fn choose(value: int32 = shared, shared: int32 = 0) -> int32:
    return value

fn main() -> None:
    print(choose(shared=42))
""",
        "7\n",
    )


def test_nested_method_argument_keeps_outer_receiver(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: explicit arguments use the caller's self.
    run_with_asan(
        tmp_path,
        """class Box:
    value: int32 = 0

    fn new(value: int32):
        self.value := value

    fn take(self, value: int32) -> int32:
        return value

    fn choose(self, other: Box, value: int32 = other.take(self.value)) -> int32:
        return value

fn main() -> None:
    let first: Box = Box(7)
    let other: Box = Box(42)
    print(first.choose(other))
""",
        "7\n",
    )


def test_generic_protocol_default_uses_specialized_prior_argument(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: generic protocol defaults bind earlier arguments.
    run_with_asan(
        tmp_path,
        """protocol Merge[T]:
    fn merge(self, first: T, second: T = first) -> T:
        ...

class Worker:
    fn merge(self, first: int32, second: int32) -> int32:
        return first + second

fn main() -> None:
    let value: Merge[int32] = Worker()
    print(value.merge(42))
""",
        "84\n",
    )


def test_protocol_suspending_default_uses_prior_named_argument(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: method defaults see staged earlier parameters.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

protocol Reader:
    fn read(self, first: int32 = 2, value: int32 = first + perform Choice.pick()) -> int32:
        ...

class Worker:
    fn read(self, first: int32, value: int32) -> int32:
        return value

fn choose(reader: Reader) -> int32 & {Choice}:
    return reader.read(first=5)

fn main() -> None:
    let reader: Reader = Worker()
    let result: int32 = handle choose(reader):
        effect Choice.pick() => resume 7
    print(result)
""",
        "12\n",
    )


@pytest.mark.parametrize("effectful_body", [False, True])
def test_direct_protocol_handle_stages_suspending_default(tmp_path: Path, effectful_body: bool) -> None:
    # docs/examples/04-expert/20-effects.sl: direct handlers cover defaults and method bodies.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

protocol Reader:
    fn read(self, first: int32 = 2, value: int32 = first + perform Choice.pick()) -> int32 EFFECT:
        ...

class Worker:
    fn read(self, first: int32, value: int32) -> int32 EFFECT:
        return value BODY

fn main() -> None:
    let reader: Reader = Worker()
    let first: int32 = 99
    let result: int32 = handle reader.read(first=5):
        effect Choice.pick() => resume 7
    print(result)
""".replace("EFFECT", "& {Choice}" if effectful_body else "").replace(
            "BODY", "+ perform Choice.pick()" if effectful_body else ""
        ),
        "19\n" if effectful_body else "12\n",
    )


def test_print_releases_protocol_method_string_result(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: owned method results are released after use.
    run_with_asan(
        tmp_path,
        """protocol Reader:
    fn read(self, text: string = input()) -> string:
        ...

class Worker:
    fn read(self, text: string) -> string:
        return text

fn main() -> None:
    let reader: Reader = Worker()
    print(reader.read())
    print(reader.read('explicit'))
""",
        "owned\nexplicit\n",
        input_data="owned\n",
    )


def test_generic_protocol_operation_keeps_witness_across_resumes(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """protocol Producer:
    type Item
    fn get(self) -> Item:
        ...

class Box[T]:
    value: T

    fn new(value: T):
        self.value = value

    fn get(self) -> T:
        return self.value

effect Choice:
    fn pick() -> Producer[Item=int32]:
        ...

fn choose() -> Producer[Item=int32] & {Choice}:
    return perform Choice.pick()

fn main() -> None:
    let value: Producer[Item=int32] = handle choose():
        effect Choice.pick():
            let first: Producer[Item=int32] = resume Box[int32](40)
            let second: Producer[Item=int32] = resume Box[int32](2)
            return first
    print(value.get())
""",
        "40\n",
    )
