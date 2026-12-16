"""Generic record captures across effect continuations."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan

pytestmark = [pytest.mark.e2e, E2E_SKIP]


def test_generic_record_local_survives_resumes(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: specialized locals survive frame cloning.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

record Box[T]:
    value: T

fn choose[T](value: T) -> T & {Choice}:
    let saved: Box[T] = Box[T] {value: value}
    perform Choice.pick()
    return saved.value

fn main() -> None:
    let label: string = input()
    let result: string = handle choose[string](label):
        effect Choice.pick():
            let first: string = resume 1
            let second: string = resume 2
            print(second)
            return first
    print(result)
    print(label)
""",
        "owned\nowned\nowned\n",
        input_data="owned\n",
    )


def test_generic_record_clause_local_survives_outer_resumes(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: specialized clause locals survive propagation.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...

record Box[T]:
    value: T

fn choose() -> string & {Choice}:
    perform Choice.first()
    return 'unused'

fn route[T](value: T, callback: Callable[T] & {Choice}) -> T & {Choice}:
    return handle callback():
        effect Choice.first():
            let saved: Box[T] = Box[T] {value: value}
            perform Choice.second()
            return saved.value

fn main() -> None:
    let label: string = input()
    let result: string = handle route[string](label, choose):
        effect Choice.first() => resume 0
        effect Choice.second():
            let first: string = resume 1
            let second: string = resume 2
            print(second)
            return first
    print(result)
    print(label)
""",
        "owned\nowned\nowned\n",
        input_data="owned\n",
    )


def test_effectful_generic_record_captures_values_across_resumes(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: record fields capture specialized parameters.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

record Box[T]:
    value: T
    bonus: int32 = perform Choice.pick()

fn make[T](value: T) -> Box[T] & {Choice}:
    return Box[T] {value: value}

fn main() -> None:
    let label: string = input()
    let text: Box[string] = handle make[string](label):
        effect Choice.pick():
            let first: Box[string] = resume 1
            let second: Box[string] = resume 2
            print(first.value)
            print(second.bonus)
            return first
    let number: Box[int32] = handle make[int32](42):
        effect Choice.pick() => resume 3
    print(text.value)
    print(label)
    print(number.value)
    print(number.bonus)
""",
        "owned\n2\nowned\nowned\n42\n3\n",
        input_data="owned\n",
    )


def test_nested_effectful_generic_record_captures_parameter(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: nested record wrappers forward captures.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

record Inner[T]:
    value: T
    bonus: int32 = perform Choice.pick()

record Outer[T]:
    inner: Inner[T]

fn make[T](value: T) -> Outer[T] & {Choice}:
    return Outer[T] {inner: Inner[T] {value: value}}

fn main() -> None:
    let label: string = input()
    let result: Outer[string] = handle make[string](label):
        effect Choice.pick() => resume 7
    print(result.inner.value)
    print(result.inner.bonus)
    print(label)
""",
        "owned\n7\nowned\n",
        input_data="owned\n",
    )


def test_effectful_record_uses_module_constant(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: record fields preserve global symbol resolution.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

const SEED: int32 = 42

record Box:
    value: int32
    bonus: int32 = perform Choice.pick()

fn make() -> Box & {Choice}:
    return Box {value: SEED}

fn main() -> None:
    let result: Box = handle make():
        effect Choice.pick() => resume 7
    print(result.value)
    print(result.bonus)
""",
        "42\n7\n",
    )


def test_record_default_propagation_preserves_handler_suffix(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: forwarded defaults preserve suspended handler clauses.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...
    fn other() -> int32:
        ...

record Box:
    value: int32 = perform Choice.other()

fn choose() -> int32 & {Choice}:
    let first: int32 = perform Choice.pick()
    if first > 0:
        let box: Box = Box {}
        return first + box.value
    return 0

fn route() -> int32 & {Choice}:
    return handle choose():
        effect Choice.pick():
            let value: int32 = resume 1
            return value + 1

fn main() -> None:
    let result: int32 = handle route():
        effect Choice.pick() => resume 1
        effect Choice.other() => resume 4
    print(result)
""",
        "6\n",
    )


def test_decorated_propagation_preserves_handler_suffix(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: decorated calls retain handler continuation suffixes.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...
    fn other() -> int32:
        ...

fn alternate() -> int32 & {Choice}:
    let first: int32 = perform Choice.pick()
    return first + perform Choice.other()

fn replace(callback: Callable[int32] & {Choice}) -> (Callable[int32] & {Choice}):
    return alternate

@replace
fn choose() -> int32 & {Choice}:
    return perform Choice.pick()

fn route() -> int32 & {Choice}:
    return handle choose():
        effect Choice.pick():
            let value: int32 = resume 1
            return value + 1

fn main() -> None:
    let result: int32 = handle route():
        effect Choice.pick() => resume 1
        effect Choice.other() => resume 4
    print(result)
""",
        "6\n",
    )


def test_effectful_record_keeps_local_and_global_captures_apart(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: a default reads its own scope, not the caller's.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

let value: int32 = 7

record Pair:
    explicit: int32
    fallback: int32 = value
    picked: int32 = perform Choice.pick()

fn make(value: int32) -> Pair & {Choice}:
    return Pair {explicit: value}

fn main() -> None:
    let pair: Pair = handle make(1):
        effect Choice.pick():
            let first: Pair = resume 3
            let second: Pair = resume 4
            print(first.picked)
            return second
    print(pair.explicit)
    print(pair.fallback)
    print(pair.picked)
""",
        "3\n1\n7\n4\n",
    )


def test_effectful_record_ignores_lambda_parameters(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: lambda parameters are not captures of the record.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn apply(callback: Callable[int32, int32], value: int32) -> int32:
    return callback(value)

record Pair:
    applied: int32
    picked: int32 = perform Choice.pick()

fn make(offset: int32) -> Pair & {Choice}:
    return Pair {applied: apply(lambda n: int32 -> int32 => n + offset, 4)}

fn shadow(n: int32) -> Pair & {Choice}:
    return Pair {applied: apply(lambda n: int32 -> int32 => n, 4) + n}

fn main() -> None:
    let captured: Pair = handle make(10):
        effect Choice.pick() => resume 3
    print(captured.applied)
    print(captured.picked)
    let shadowed: Pair = handle shadow(20):
        effect Choice.pick() => resume 5
    print(shadowed.applied)
""",
        "14\n3\n24\n",
    )


def test_effectful_record_types_captures_in_its_own_function(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: names of other functions do not type a capture.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

class Limits:
    pub size: int32
    fn new(size: int32):
        self.size = size

record Pair:
    name: string
    size: int32
    picked: int32 = perform Choice.pick()

fn unrelated(size: string) -> string:
    let limits: string = size
    return limits

fn make(size: int32, name: string) -> Pair & {Choice}:
    let limits: Limits = Limits(size)
    return Pair {name: name, size: limits.size + size}

fn main() -> None:
    let name: string = unrelated(input())
    let pair: Pair = handle make(1, name):
        effect Choice.pick():
            let first: Pair = resume 3
            let second: Pair = resume 4
            print(first.name)
            return second
    print(pair.name)
    print(pair.size)
    print(pair.picked)
""",
        "owned\nowned\n2\n4\n",
        input_data="owned\n",
    )
