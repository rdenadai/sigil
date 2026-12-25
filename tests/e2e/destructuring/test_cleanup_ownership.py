"""Cleanup coverage for docs/examples/02-intermediate/18-destructuring.sl."""

import shutil
import sys

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_asan

pytestmark = [
    pytest.mark.e2e,
    E2E_SKIP,
    pytest.mark.skipif(
        sys.platform != "linux" or shutil.which("opt") is None, reason="Linux and LLVM opt required for ASan"
    ),
]


def test_tuple_releases_method_returned_list_after_copy(tmp_path):
    run_asan(
        tmp_path,
        """class Source:
    pub fn values(self) -> list[int32]:
        return [1, 2]
fn main() -> None:
    let source = Source()
    let (items,) = (source.values(),)
    print(items)
""",
        "[1, 2]\n",
    )


def test_tuple_releases_method_returned_string(tmp_path):
    run_asan(
        tmp_path,
        """class Source:
    pub fn message(self) -> string:
        return `message {1}`
fn main() -> None:
    let source = Source()
    let (text,) = (source.message(),)
    print(text)
""",
        "message 1\n",
    )


def test_catch_conditional_tracking_with_finally(tmp_path):
    run_asan(
        tmp_path,
        """fn fail() -> Result[int32, string]:
    return Err(`failed {9}`)
fn run(flag: bool) -> Result[None, string]:
    try:
        let value = try fail()
    catch Err(error):
        if flag:
            return Ok(None)
        else:
            return Err(error)
    finally:
        print(1)
    return Ok(None)
fn main() -> None:
    let _ = run(true)
    let _ = run(false)
""",
        "1\n1\n",
    )


def test_catch_conditional_tracking_with_fallthrough(tmp_path):
    run_asan(
        tmp_path,
        """fn fail() -> Result[int32, string]:
    return Err(`failed {9}`)
fn run(flag: bool) -> Result[int32, string]:
    try:
        let value = try fail()
    catch Err(error):
        if flag:
            print(error)
    return Ok(0)
fn main() -> None:
    let _ = run(true)
    let _ = run(false)
""",
        "failed 9\n",
    )


def test_failing_nested_record_argument_releases_prefix(tmp_path):
    run_asan(
        tmp_path,
        """record Inner:
    value: complex
record Outer:
    inner: Inner
    number: int32
fn make() -> complex:
    return 5i
fn fail() -> Result[int32, string]:
    return Err(`failed {9}`)
fn consume(value: Outer) -> int32:
    return value.number
fn run() -> Result[int32, string]:
    let answer = consume(Outer { inner: Inner { value: make() }, number: try fail() })
    return Ok(answer)
fn main() -> None:
    for index in 0..10:
        let _ = run()
""",
        "",
    )


def test_successful_nested_record_argument_releases_prefix(tmp_path):
    run_asan(
        tmp_path,
        """record Inner:
    value: complex
record Outer:
    inner: Inner
    number: int32
fn make() -> complex:
    return 5i
fn consume(value: Outer) -> int32:
    print(value.inner.value)
    return value.number
fn main() -> None:
    print(consume(Outer { inner: Inner { value: make() }, number: 42 }))
""",
        "0+5i\n42\n",
    )


def test_nested_record_partial_failure_releases_each_owner_once(tmp_path):
    run_asan(
        tmp_path,
        """record Inner:
    text: string
record Outer:
    inner: Inner
    value: complex
    number: int32
fn fail() -> Result[int32, string]:
    return Err(`failed`)
fn consume(value: Outer) -> int32:
    return value.number
fn run() -> Result[int32, string]:
    let answer = consume(Outer { inner: Inner { text: `hello {42}` }, value: 2i, number: try fail() })
    return Ok(answer)
fn main() -> None:
    let _ = run()
""",
        "",
    )


def test_nested_record_in_tuple_partial_failure_releases_once(tmp_path):
    run_asan(
        tmp_path,
        """record Inner:
    text: string
record Outer:
    inner: Inner
fn fail() -> Result[int32, string]:
    return Err(`failed {42}`)
fn run() -> Result[int32, string]:
    let (item, number) = (Outer { inner: Inner { text: `hello {42}` } }, try fail())
    return Ok(number)
fn main() -> None:
    let _ = run()
""",
        "",
    )


@pytest.mark.parametrize(
    ("result_type", "constructor"), [("Result[Cell, string]", "Ok"), ("Result[string, Cell]", "Err")]
)
def test_result_wrapped_record_partial_failure_releases_prefix(tmp_path, result_type, constructor):
    source = """record Cell:
    value: complex
record Envelope:
    item: RESULT_TYPE
    number: int32
fn make() -> complex:
    return 6i
fn fail() -> Result[int32, string]:
    return Err(`failure {8}`)
fn run() -> Result[int32, string]:
    let envelope = Envelope { item: CONSTRUCTOR(Cell { value: make() }), number: try fail() }
    return Ok(0)
fn main() -> None:
    for index in 0..10:
        let _ = run()
"""
    run_asan(tmp_path, source.replace("RESULT_TYPE", result_type).replace("CONSTRUCTOR", constructor), "")


def test_result_wrapped_record_success_releases_once(tmp_path):
    run_asan(
        tmp_path,
        """record Cell:
    value: complex
record Envelope:
    item: Result[Cell, string]
    number: int32
fn make() -> complex:
    return 6i
fn consume(value: Envelope) -> int32:
    return value.number
fn main() -> None:
    print(consume(Envelope { item: Ok(Cell { value: make() }), number: 42 }))
""",
        "42\n",
    )


def test_owned_record_member_in_tuple(tmp_path):
    run_asan(
        tmp_path,
        """record Cell:
    text: string
    unused: Option[complex] = None
class Holder:
    cell: Cell
    fn new(cell: Cell):
        self.cell = cell
fn main() -> None:
    let holder = Holder(Cell { text: `hello {42}` })
    let pair = (holder.cell,)
    let (cell,) = pair
    print(cell.text)
""",
        "hello 42\n",
    )


def test_try_raw_ok_record_releases_original(tmp_path):
    run_asan(
        tmp_path,
        """record Cell:
    text: string
    unused: Option[complex] = None
fn run() -> Result[int32, string]:
    let cell: Cell = try Ok(Cell { text: `hello {42}` })
    print(cell.text)
    return Ok(0)
fn main() -> None:
    let _ = run()
""",
        "hello 42\n",
    )


@pytest.mark.parametrize(
    ("source", "output"),
    [
        (
            """fn main() -> None:
    for item in match true:
        true => [1, 2]
        _ => [3, 4]
    :
        print(item)
""",
            "1\n2\n",
        ),
        (
            """record Box:
    value: complex
fn make_reader(box: Box) -> Callable[int32, bool]:
    return lambda unused: int32 -> bool => box.value == 2i
fn main() -> None:
    let reader = make_reader(Box { value: 2i })
    print(reader(0))
""",
            "true\n",
        ),
        (
            """fn unpack[T](x: T) -> None:
    let y = x
    let z = (y := x)
    return None
fn main() -> None:
    unpack(2i)
    unpack(`hello {42}`)
""",
            "",
        ),
        (
            """fn run() -> Result[None, string]:
    let failure: Result[int32, string] = Err(`failed {42}`)
    try:
        let value = try (failure := failure)
    catch Err(error):
        print(error)
    match failure:
        Err(text) => print(text)
        _ => print('ok')
    return Ok(None)
fn main() -> None:
    let _ = run()
""",
            "failed 42\nfailed 42\n",
        ),
        (
            """fn make() -> complex:
    return 2i
fn discard() -> None:
    match (make(), 0):
        _ => 0
    return None
fn main() -> None:
    discard()
""",
            "",
        ),
        (
            """fn main() -> Result[None, PipelineError]:
    let result: Result[complex, PipelineError] = Ok(2i)
    return ((try result) == 2i) ? Ok(None) : Ok(None)
""",
            "",
        ),
        (
            """fn make() -> tuple[list[int32], complex, string]:
    return ([1], 2i, `hello {42}`)
fn main() -> None:
    let (inner,) = (make(),)
    let (values, number, text) = inner
    print(text)
""",
            "hello 42\n",
        ),
    ],
    ids=["loop", "closure", "generic-assignment", "catch-assignment", "raw-match", "main-return", "snapshot"],
)
def test_review_ownership_regressions(tmp_path, source, output):
    run_asan(tmp_path, source, output)


@pytest.mark.parametrize(
    ("source", "output"),
    [
        (
            """class Holder[T]:
    value: T
    fn new(value: T):
        self.value = value
fn assign[T](holder: Holder[T], value: T) -> None:
    let copy = (holder.value := value)
    return None
fn main() -> None:
    let s = Holder[string](`hello {42}`)
    let c = Holder[complex](2i)
    assign(c, 3i)
    assign(s, `other {1}`)
    print(s.value)
""",
            "other 1\n",
        ),
        (
            """record Box:
    value: complex
fn main() -> None:
    let replace = lambda box: Box -> Box => (box := Box { value: 3i })
    let original = Box { value: 2i }
    replace(original)
    print(original.value)
""",
            "0+2i\n",
        ),
        (
            """record Cell:
    value: complex
fn main() -> None:
    let f = lambda unused: int32 -> Cell => Cell { value: 2i }
    let cell = f(1)
    print(cell.value)
""",
            "0+2i\n",
        ),
        (
            """fn run() -> Result[int32, string]:
    let message = `old {1}`
    try:
        let value: int32 = try Err(message := `failed {42}`)
    catch Err(error):
        print(error)
    print(message)
    return Ok(0)
fn main() -> None:
    let _ = run()
""",
            "failed 42\nfailed 42\n",
        ),
        (
            """fn run() -> Result[int32, string]:
    let result: Result[string, string] = Ok(`hello {42}`)
    let text = try (result := result)
    print(text)
    return Ok(0)
fn main() -> None:
    let _ = run()
""",
            "hello 42\n",
        ),
        (
            """fn make() -> complex:
    return 2i
fn main() -> None:
    let value = true ? (make(),) : (make(),)
""",
            "",
        ),
        (
            """fn make() -> complex:
    return 2i
fn main() -> None:
    match true:
        _ => (make(),)
""",
            "",
        ),
        (
            """fn make() -> complex:
    return 2i
fn check() -> Result[bool, string]:
    return Err(`bad {42}`)
fn run() -> Result[int32, string]:
    let chosen = match (make(),):
        (2i,) if try check() => 1
        _ => 0
    return Ok(chosen)
fn main() -> None:
    let _ = run()
""",
            "",
        ),
    ],
    ids=[
        "field-assignment",
        "lambda-parameter",
        "lambda-return",
        "err-assignment",
        "try-success",
        "ternary",
        "arm",
        "guard",
    ],
)
def test_additional_review_ownership(tmp_path, source, output):
    run_asan(tmp_path, source, output)


@pytest.mark.parametrize(
    ("source", "output"),
    [
        (
            """record Box:
    value: complex
fn main() -> None:
    let original = Box { value: 2i }
    fn replace(box: Box) -> None:
        box := Box { value: 3i }
        return None
    replace(original)
    print(original.value)
""",
            "0+2i\n",
        ),
        (
            """fn make(value: int32) -> complex:
    return 2i
fn main() -> None:
    let f = lambda value: int32 -> complex => value |> make
    let result = f(1)
    print(result)
""",
            "0+2i\n",
        ),
        (
            """record Box:
    value: complex
fn relay[T](value: T) -> T:
    let identity = lambda item: T -> T => item
    return identity(value)
fn main() -> None:
    let original = Box { value: 2i }
    let copy = relay(original)
    print(copy.value)
""",
            "0+2i\n",
        ),
        (
            """record Box:
    value: complex
fn make() -> Box:
    return Box { value: 2i }
fn main() -> None:
    let current: Option[Box] = None
    current := make()
""",
            "",
        ),
        (
            """fn fail() -> Result[int32, string]:
    return Err(`failed {42}`)
fn main() -> None:
    let f = lambda value: complex -> Result[int32, string] => Ok((try Ok(1)) + (try fail()))
    let _ = f(2i)
""",
            "",
        ),
        (
            """fn check(index: int32) -> Result[string, string]:
    if index == 0:
        return Ok(`hello {index}`)
    return Err(`failed {index}`)
fn run() -> Result[int32, string]:
    for index in 0..2:
        try:
            let (text,) = (try check(index),)
            print(text)
        catch Err(error):
            print(error)
    return Ok(0)
fn main() -> None:
    let _ = run()
""",
            "hello 0\nfailed 1\n",
        ),
        (
            """fn fail() -> Result[int32, string]:
    return Err(`failed {42}`)
fn run() -> Result[int32, string]:
    let text = `hello {42}`
    let pair = (text, try fail())
    return Ok(0)
fn main() -> None:
    let _ = run()
""",
            "",
        ),
    ],
    ids=[
        "local-parameter",
        "pipeline-return",
        "generic-lambda",
        "optional-assignment",
        "second-try",
        "loop-slot",
        "tuple-prefix",
    ],
)
def test_latest_review_ownership(tmp_path, source, output):
    run_asan(tmp_path, source, output)


@pytest.mark.parametrize(
    ("source", "output"),
    [
        (
            """record Inner:
    text: string
    value: complex
record Outer:
    item: Inner
fn make(number: int32) -> Inner:
    return Inner { text: `hello {42}`, value: 2i }
fn main() -> None:
    let outer = Outer { item: 1 |> make }
    print(outer.item.text)
""",
            "hello 42\n",
        ),
        (
            """fn make() -> Result[Iterator[int32], complex]:
    return Ok(iter([1, 2]))
fn run() -> Result[int32, complex]:
    let step = next(try make())
    return Ok(0)
fn main() -> None:
    let _ = run()
""",
            "",
        ),
        (
            """fn make() -> Result[list[int32], complex]:
    return Ok([1, 2, 3])
fn run() -> Result[int32, complex]:
    for item in try make():
        print(item)
    return Ok(0)
fn main() -> None:
    let _ = run()
""",
            "1\n2\n3\n",
        ),
        (
            """record Error:
    value: complex
fn relay[T](result: Result[int32, T]) -> Result[int32, T]:
    let value = try result
    return Ok(value)
fn main() -> None:
    let error = Error { value: 2i }
    let result: Result[int32, Error] = Err(error)
    let forwarded = relay(result)
    match forwarded:
        Err(error) => print(error.value)
        _ => print(0)
""",
            "0+2i\n",
        ),
        (
            """fn fetch() -> tuple[int32, complex]:
    return (1, 2i)
fn choose() -> tuple[complex, complex]:
    return match true:
        _ => fetch()
fn main() -> None:
    let value = choose()
""",
            "",
        ),
        (
            """fn make() -> complex:
    return 2i
fn main() -> None:
    let f = lambda unused: int32 -> Result[complex, string] => Ok(make())
    let result = f(1)
""",
            "",
        ),
    ],
    ids=["pipe-record", "next-try", "loop-try", "generic-error", "match-coercion", "owned-result-lambda"],
)
def test_latest_review_boundaries(tmp_path, source, output):
    run_asan(tmp_path, source, output)


@pytest.mark.parametrize(
    ("source", "output"),
    [
        (
            """fn fail() -> Result[int32, string]:
    return Err(`failed {42}`)
fn run() -> Result[int32, string]:
    try:
        fn inner() -> Result[int32, string]:
            return Ok(try fail())
        let value = try inner()
    catch Err(error):
        print(error)
    return Ok(0)
fn main() -> None:
    let _ = run()
""",
            "failed 42\n",
        ),
        (
            """fn check() -> Result[bool, string]:
    return Err(`failed {42}`)
fn run() -> Result[int32, string]:
    try:
        let chosen = match `hello {42}`:
            text if try check() => 1
            _ => 0
    catch Err(error):
        print(error)
    return Ok(0)
fn main() -> None:
    let _ = run()
""",
            "failed 42\n",
        ),
    ],
    ids=["local-function-handler", "match-guard-handler"],
)
def test_existing_handler_cleanup_boundaries(tmp_path, source, output):
    run_asan(tmp_path, source, output)


@pytest.mark.parametrize(
    ("source", "output"),
    [
        (
            """record Cell:
    values: list[int32]
    unused: Option[complex] = None
class Holder:
    cell: Cell
    fn new(cell: Cell):
        self.cell = cell
fn main() -> None:
    let holder = Holder(Cell { values: [1, 2] })
    for item in holder.cell.values:
        print(item)
""",
            "1\n2\n",
        ),
        (
            """fn make() -> complex:
    return 2i
fn run() -> int32:
    for index in 0..2:
        try:
            let value = make()
            if index == 0:
                continue
        finally:
            print('cleanup')
    return 0
fn main() -> None:
    print(run())
""",
            "cleanup\ncleanup\n0\n",
        ),
        (
            """fn make() -> Result[range[int32], complex]:
    return Ok(0..2)
fn run() -> Result[int32, complex]:
    for item in try make():
        print(item)
    return Ok(0)
fn main() -> None:
    let _ = run()
""",
            "0\n1\n",
        ),
        (
            """fn keep(text: string, value: int32) -> string:
    return text
fn main() -> None:
    let m: map[int32, string] = {1: `hello {42}`}
    let result = reduce(range(0, 1), m.get(1, 'fallback'), keep)
""",
            "",
        ),
        (
            """fn main() -> None:
    let label = `hello {42}`
    fn callback(value: int32) -> None:
        print(label)
        return None
    let result = each([1], match true:
        _ => callback
    )
""",
            "hello 42\n",
        ),
        (
            """fn fail() -> Result[int32, string]:
    return Err(`failed {42}`)
fn run() -> Result[int32, string]:
    try:
        let chosen = match 2i:
            value if true => try fail()
            _ => 0
    catch Err(error):
        print(error)
    return Ok(0)
fn main() -> None:
    let _ = run()
""",
            "failed 42\n",
        ),
        (
            """fn fail() -> Result[int32, string]:
    return Err(`failed {42}`)
fn run() -> Result[int32, string]:
    try:
        let operation = lambda unused: int32 -> Result[int32, string] => Ok(try fail())
        let value = try operation(0)
    catch Err(error):
        print(error)
    return Ok(0)
fn main() -> None:
    let _ = run()
""",
            "failed 42\n",
        ),
    ],
    ids=[
        "projection-loop",
        "finally-continue",
        "range-loop",
        "reduce-seed",
        "each-callback",
        "match-arm",
        "lambda-handler",
    ],
)
def test_review_control_and_pipeline_ownership(tmp_path, source, output):
    run_asan(tmp_path, source, output)
