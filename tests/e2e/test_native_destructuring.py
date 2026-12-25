"""Native coverage for docs/examples/02-intermediate/18-destructuring.sl."""

import shutil
import signal
import sys

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_asan, run_program

pytestmark = [pytest.mark.e2e, E2E_SKIP]


def test_module_and_local_destructuring(tmp_path):
    result = run_program(
        tmp_path,
        """record Point:
    x: int32
    y: int32

export let (width, height) = (10, 20)

fn main() -> int32:
    let Point { x, y: vertical } = Point { x: width, y: height }
    let (first, ...rest) = (x, vertical, 5)
    let (second, third) = rest
    return first + second + third
""",
    )
    assert result.returncode == 35, result.stderr


def test_imported_exported_rest_and_single_evaluation(tmp_path):
    (tmp_path / "state.sl").write_text("""module state
fn values() -> tuple[int32, int32, int32]:
    print('once')
    return (1, 2, 3)
export let (first, ...rest) = values()
""")
    result = run_program(
        tmp_path,
        """from state import first as number, rest
fn main() -> int32:
    let (second, third) = rest
    return number + second + third
""",
        capture_native_output=True,
    )
    assert result.returncode == 6, result.stderr
    assert result.stdout == "once\n"


def test_imported_record_pattern_bindings(tmp_path):
    (tmp_path / "state.sl").write_text("""record Point:
    x: int32
    y: int32
export let Point { x: first, y: second } = Point { x: 3, y: 7 }
""")
    result = run_program(tmp_path, """from state import first, second
fn main() -> None:
    print(first)
    print(second)
""", capture_native_output=True)
    assert result.returncode == 0, result.stderr
    assert result.stdout == "3\n7\n"


def test_empty_tuple_in_list_and_empty_rest(tmp_path):
    result = run_program(
        tmp_path,
        """fn main() -> int32:
    let (one, two, ...empty) = (1, 2)
    let values: list[tuple[]] = [empty, ()]
    return int32(len(values)) + one + two
""",
    )
    assert result.returncode == 5, result.stderr


def test_managed_values_survive_owned_source(tmp_path):
    result = run_program(
        tmp_path,
        """record Box:
    text: string
    values: list[int32]

fn make() -> Box:
    return Box { text: `hello {42}`, values: [10, 20] }

fn main() -> int32:
    let Box { text, values } = make()
    print(text)
    return values.get(0) + values.get(1)
""",
        capture_native_output=True,
    )
    assert result.returncode == 30, result.stderr
    assert result.stdout == "hello 42\n"


def test_imported_record_alias_and_generic_pattern(tmp_path):
    (tmp_path / "models.sl").write_text("""module models
export record Box[T]:
    value: T
""")
    result = run_program(
        tmp_path,
        """from models import Box as Container
fn main() -> int32:
    let Container { value: answer } = Container[int32] { value: 42 }
    return answer
""",
    )
    assert result.returncode == 42, result.stderr


def test_rest_keeps_complex_values_alive(tmp_path):
    result = run_program(
        tmp_path,
        """fn main() -> int32:
    let (number, ...tail) = (1, complex(2, 3), 'x')
    let (point, label) = tail
    print(point)
    print(label)
    return number
""",
        capture_native_output=True,
    )
    assert result.returncode == 1, result.stderr
    assert result.stdout == "2+3i\nx\n"


def test_nested_record_and_tuple_patterns(tmp_path):
    result = run_program(
        tmp_path,
        """record Box:
    pair: tuple[int32, int32, int32]

fn main() -> int32:
    let (Box { pair: (first, ...tail) }, _) = (Box { pair: (1, 2, 3) }, 9)
    let (second, third) = tail
    return first + second + third
""",
    )
    assert result.returncode == 6, result.stderr


def test_record_complex_binding_from_temporary(tmp_path):
    result = run_program(
        tmp_path,
        """record Box:
    value: complex

fn make() -> Box:
    return Box { value: complex(2, 3) }

fn main() -> int32:
    let Box { value } = make()
    print(value)
    return 0
""",
        capture_native_output=True,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == "2+3i\n"


def test_record_complex_return_without_destructuring(tmp_path):
    result = run_program(
        tmp_path,
        """record Box:
    value: complex
fn make() -> Box:
    return Box { value: complex(2, 3) }
fn main() -> None:
    let box = make()
    print(box.value)
""",
        capture_native_output=True,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == "2+3i\n"


def test_exported_binding_reexport_uses_same_global(tmp_path):
    (tmp_path / "state.sl").write_text("""module state
let (counter, other) = (1, 2)
export counter
""")
    (tmp_path / "facade.sl").write_text("""module facade
from state import counter as value
export value
""")
    result = run_program(
        tmp_path,
        """import state
from facade import value
fn main() -> int32:
    state.counter := 41
    return value + 1
""",
    )
    assert result.returncode == 42, result.stderr


def test_generic_function_destructures_record(tmp_path):
    result = run_program(
        tmp_path,
        """record Box[T]:
    value: T
fn unpack[T](box: Box[T]) -> T:
    let Box { value } = box
    return value
fn main() -> int32:
    return unpack(Box[int32] { value: 42 })
""",
    )
    assert result.returncode == 42, result.stderr


def test_closure_retains_destructured_value(tmp_path):
    result = run_program(
        tmp_path,
        """fn make() -> Callable[int32]:
    let (text, _) = (`hello {42}`, 1)
    fn length() -> int32:
        return int32(len(text))
    return length
fn main() -> int32:
    let length = make()
    return length()
""",
    )
    assert result.returncode == 8, result.stderr


def test_exported_record_binding_from_tuple(tmp_path):
    (tmp_path / "state.sl").write_text("""module state
export record Box:
    value: int32
export let (box, _) = (Box { value: 42 }, 0)
""")
    result = run_program(
        tmp_path,
        """from state import box
fn main() -> int32:
    return box.value
""",
    )
    assert result.returncode == 42, result.stderr


def test_imported_managed_global_survives_initializer(tmp_path):
    (tmp_path / "state.sl").write_text("""module state
fn values() -> tuple[string, complex]:
    return (`value {42}`, 2i)
export let (text, ...rest) = values()
""")
    result = run_program(
        tmp_path,
        """from state import text, rest
fn main() -> None:
    let (number,) = rest
    print(text)
    print(number)
""",
        capture_native_output=True,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == "value 42\n0+2i\n"


def test_record_pattern_resolves_fields_by_name(tmp_path):
    result = run_program(
        tmp_path,
        """record Point:
    x: int32
    y: int32
fn main() -> int32:
    let Point { y: vertical, x } = Point { x: 4, y: 2 }
    return x * 10 + vertical
""",
    )
    assert result.returncode == 42, result.stderr


def test_managed_destructuring_inside_loop_with_continue_and_break(tmp_path):
    result = run_program(
        tmp_path,
        """fn main() -> int32:
    let total: int32 = 0
    for index in 0..3:
        let (label, ...tail) = (`item {index}`, index, index + 1)
        let (first, second) = tail
        if first == 0:
            continue
        total += int32(len(label)) + second
        if first == 2:
            break
    return total
""",
    )
    assert result.returncode == 17, result.stderr


def test_destructure_record_literal_with_complex_field(tmp_path):
    result = run_program(
        tmp_path,
        """record Box:
    value: complex
fn main() -> None:
    let Box { value } = Box { value: complex(2, 3) }
    print(value)
""",
        capture_native_output=True,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == "2+3i\n"


def test_shadowed_destructuring_does_not_replace_outer_binding(tmp_path):
    result = run_program(
        tmp_path,
        """fn main() -> int32:
    let (value, _) = (42, 0)
    if true:
        let (value, ...rest) = (1, 2, 3)
        print(value)
    return value
""",
        capture_native_output=True,
    )
    assert result.returncode == 42, result.stderr
    assert result.stdout == "1\n"


@pytest.mark.skipif(sys.platform != "linux", reason="LLVM trap signal assertion is Linux-specific")
def test_destructuring_preserves_frozen_record_fields(tmp_path):
    result = run_program(
        tmp_path,
        """record Holder:
    values: list[int32]
fn main() -> None:
    let source: list[int32] = [1]
    let holder = Holder { values: source }
    let Holder { values } = holder
    source.append(2)
    values.append(3)
    print(values.len())
""",
        capture_native_output=True,
    )
    assert result.returncode in {-signal.SIGILL, -signal.SIGTRAP}, result.stderr


def test_destructured_frozen_field_does_not_freeze_original_source(tmp_path):
    result = run_program(
        tmp_path,
        """record Holder:
    values: list[int32]
fn main() -> int32:
    let source: list[int32] = [1]
    let holder = Holder { values: source }
    let Holder { values } = holder
    source.append(2)
    if source.len() != int64(2):
        return 1
    if values.len() != int64(1):
        return 2
    return 0
""",
        capture_native_output=True,
    )
    assert result.returncode == 0, result.stderr


def test_record_literal_with_complex_as_function_argument(tmp_path):
    result = run_program(
        tmp_path,
        """record Box:
    value: complex
fn consume(box: Box) -> int32:
    let Box { value } = box
    print(value)
    return 0
fn main() -> int32:
    return consume(Box { value: 2i })
""",
        capture_native_output=True,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == "0+2i\n"


def test_grouped_binding_inside_tuple(tmp_path):
    result = run_program(
        tmp_path,
        """fn main() -> int32:
    let ((first), second) = (1, 2)
    return first + second
""",
    )
    assert result.returncode == 3, result.stderr


def test_record_default_complex_and_managed_argument(tmp_path):
    result = run_program(
        tmp_path,
        """record Box:
    value: complex = 2i
    text: string = `hello {42}`
fn consume(box: Box) -> None:
    let Box { value, text } = box
    print(value)
    print(text)
    return None
fn main() -> None:
    consume(Box {})
""",
        capture_native_output=True,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == "0+2i\nhello 42\n"


def test_empty_rest_is_hashable_and_round_trips_through_collections(tmp_path):
    result = run_program(
        tmp_path,
        """fn main() -> int32:
    let (first, ...rest) = (1,)
    let keys: set[tuple[]] = {rest, ()}
    let mapping: map[tuple[], int32] = {rest: 41}
    if keys.len() == int64(1):
        return mapping.get((), 0) + first
    return 0
""",
    )
    assert result.returncode == 42, result.stderr


def test_nested_empty_tuple_preserves_collection_keys(tmp_path):
    result = run_program(
        tmp_path,
        """fn main() -> int32:
    let (first, ...empty) = (1,)
    let values: set[tuple[tuple[], int8]] = {(empty, int8(1)), (empty, int8(2))}
    return int32(values.len())
""",
    )
    assert result.returncode == 2, result.stderr


def test_try_propagates_owned_record_error(tmp_path):
    result = run_program(
        tmp_path,
        """record Failure:
    text: string
    unused: Option[complex] = None
fn fail() -> Result[int32, Failure]:
    return Err(Failure { text: `bad {42}` })
fn forward() -> Result[int32, Failure]:
    let (value, _) = (try fail(), 0)
    print(99)
    return Ok(value)
fn main() -> None:
    let result = forward()
    match result:
        Err(error) => print(error.text)
        _ => print(0)
""",
        capture_native_output=True,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == "bad 42\n"


def test_rest_only_and_discarded_rest_evaluate_source_once(tmp_path):
    result = run_program(
        tmp_path,
        """fn values() -> tuple[int32, int32]:
    print('bound')
    return (1, 2)
fn discarded() -> tuple[int32, int32]:
    print('discarded')
    return (1, 2)
fn main() -> int32:
    let (...whole,) = values()
    let (first, ..._) = whole
    let (..._,) = discarded()
    return first
""",
        capture_native_output=True,
    )
    assert result.returncode == 1, result.stderr
    assert result.stdout == "bound\ndiscarded\n"


@pytest.mark.skipif(
    sys.platform != "linux" or shutil.which("opt") is None, reason="Linux and LLVM opt required for ASan"
)
@pytest.mark.parametrize(
    ("source", "expected"),
    [
        (
            """fn first() -> Result[string, complex]:
    return Ok(`hello {42}`)
fn second() -> Result[string, complex]:
    return Err(2i)
fn run() -> Result[None, complex]:
    let (a, b) = (try first(), try second())
    print(a)
    print(b)
    return Ok(None)
fn main() -> None:
    let _ = run()
""",
            "",
        ),
        (
            """fn make() -> Result[string, complex]:
    return Ok(`hello {42}`)
fn run() -> Result[None, complex]:
    let (first, second) = (try make(), try make())
    print(first)
    print(second)
    return Ok(None)
fn main() -> None:
    let _ = run()
""",
            "hello 42\nhello 42\n",
        ),
        (
            """record Box:
    value: complex
fn main() -> None:
    let original: Result[Box, string] = Ok(Box { value: 2i })
    let fallback = Box { value: 3i }
    let selected = match original:
        Ok(item) if true => fallback
        _ => fallback
    print(selected.value)
""",
            "0+3i\n",
        ),
        (
            """record Box[T]:
    value: T
fn unpack[T](x: T) -> None:
    let Box { value } = Box[T] { value: true ? x : x }
    return None
fn main() -> None:
    let a = Box[complex] { value: 2i }
    let b = Box[string] { value: `hello {42}` }
    unpack(2i)
    unpack(`hello {42}`)
""",
            "",
        ),
        (
            """record Box:
    value: complex
fn main() -> None:
    let original: Result[Box, string] = Ok(Box { value: 2i })
    let fallback = Box { value: 3i }
    let selected = match original:
        Ok(item) => item
        _ => fallback
    print(selected.value)
""",
            "0+2i\n",
        ),
        (
            """record Inner:
    pair: tuple[complex, string]
record Outer:
    item: Option[Inner]
fn make() -> tuple[complex, string]:
    return (2i, `hello {42}`)
fn main() -> None:
    let Outer { item: _ } = Outer { item: Inner { pair: make() } }
""",
            "",
        ),
        (
            """fn make() -> Result[string, complex]:
    return Ok(`hello {42}`)
fn run() -> Result[int32, complex]:
    let (text, _) = (try make(), 0)
    print(text)
    return Ok(0)
fn main() -> None:
    let _ = run()
""",
            "hello 42\n",
        ),
        (
            """fn run() -> Result[int32, complex]:
    try:
        let value: int32 = try Err(2i)
        return Ok(value)
    catch Err(error):
        print(error)
        return Ok(0)
fn main() -> None:
    let _ = run()
""",
            "0+2i\n",
        ),
        (
            """fn make() -> Result[complex, string]:
    return Ok(2i)
fn run(flag: bool) -> Result[complex, string]:
    try:
        if flag:
            return Ok(try make())
        return Ok(3i)
    catch Err(error):
        print(error)
        return Ok(0i)
    finally:
        print(1)
fn main() -> None:
    let _ = run(false)
    let _ = run(true)
""",
            "1\n1\n",
        ),
        (
            """record Box:
    value: complex = 2i
    text: string = `hello {42}`
fn consume(box: Box) -> None:
    let Box { value, text } = box
    print(value)
    print(text)
    return None
fn main() -> None:
    consume(Box {})
    let (first, ...tail) = (1, Box {}, `world {2}`)
    let (Box { value, text }, label) = tail
    print(value)
    print(text)
    print(label)
""",
            "0+2i\nhello 42\n0+2i\nhello 42\nworld 2\n",
        ),
        (
            """record Box:
    pair: tuple[complex, string]
fn make() -> tuple[complex, string]:
    return (2i, `hello {42}`)
fn main() -> None:
    let Box { pair: (_, text) } = Box { pair: make() }
    print(text)
""",
            "hello 42\n",
        ),
        (
            """fn run() -> Result[int32, string]:
    let result: Result[tuple[complex], string] = Ok((2i,))
    let (value,) = try result
    print(value)
    return Ok(0)
fn main() -> None:
    let _ = run()
""",
            "0+2i\n",
        ),
        (
            """fn main() -> None:
    let (value) = 2i
    let (_) = 3i
    print(value)
""",
            "0+2i\n",
        ),
        (
            """record Failure:
    text: string
    unused: Option[complex] = None
fn fail() -> Result[int32, Failure]:
    return Err(Failure { text: `bad {42}` })
fn forward() -> Result[int32, Failure]:
    let (value, _) = (try fail(), 0)
    return Ok(value)
fn main() -> None:
    let _ = forward()
""",
            "",
        ),
        (
            """record Failure:
    text: string
    unused: Option[complex] = None
fn fail() -> Result[int32, Failure]:
    return Err(Failure { text: `bad {42}` })
fn recover() -> Result[int32, Failure]:
    try:
        let (value, _) = (try fail(), 0)
        return Ok(value)
    catch Err(error):
        print(error.text)
        return Ok(0)
    finally:
        print(1)
fn main() -> None:
    let _ = recover()
""",
            "bad 42\n1\n",
        ),
        (
            """class Factory:
    fn values() -> tuple[string, int32]:
        return (`hello {42}`, 0)
fn main() -> None:
    let factory = Factory()
    let (text, _) = factory.values()
    print(text)
""",
            "hello 42\n",
        ),
        (
            """record Failure:
    text: string
    value: Option[complex] = None
fn recover() -> Result[int32, Failure]:
    let result: Result[int32, Failure] = Err(Failure { text: `bad {42}`, value: 2i })
    try:
        let (value, _) = (try result, 0)
        return Ok(value)
    catch Err(error):
        print(error.text)
        return Ok(0)
    finally:
        print(1)
fn main() -> None:
    let _ = recover()
""",
            "bad 42\n1\n",
        ),
        (
            """record Box:
    value: string
    ignored: string
fn main() -> None:
    for index in 0..4:
        let (first, _, ..._) = (`first {42}`, `skip {42}`, `tail {42}`)
        let Box { value } = Box { value: first, ignored: `ignored {42}` }
        if index == 0:
            continue
        print(value)
        if index == 2:
            break
""",
            "first 42\nfirst 42\n",
        ),
    ],
)
def test_destructuring_ownership_with_asan(tmp_path, source, expected):
    run_asan(tmp_path, source, expected)
