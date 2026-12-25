"""Ownership coverage for docs/examples/02-intermediate/18-destructuring.sl."""

import shutil
import sys

import pytest

from tests.e2e.native_harness import E2E_SKIP
from tests.e2e.native_harness import run_asan

pytestmark = [
    pytest.mark.e2e,
    E2E_SKIP,
    pytest.mark.skipif(
        sys.platform != "linux" or shutil.which("opt") is None, reason="Linux and LLVM opt required for ASan"
    ),
]


@pytest.mark.parametrize("abort", [False, True])
def test_effectful_assignment_replaces_managed_values(tmp_path, abort):
    handler = (
        "abort 0"
        if abort
        else "let first = resume ([1, 2], `first {1}`)\n"
        "            let second = resume ([3], `second {2}`)\n"
        "            return first + second"
    )
    run_asan(
        tmp_path,
        f"""effect Choice:
    fn pick() -> tuple[list[int32], string]:
        ...
fn choose() -> int32 & {{Choice}}:
    let values: list[int32] = [9]
    let text: string = `old {{0}}`
    (values, text) := perform Choice.pick()
    print(values)
    print(text)
    return 1
fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick():
            {handler}
    print(result)
""",
        "0\n" if abort else "[1, 2]\nfirst 1\n[3]\nsecond 2\n2\n",
    )


@pytest.mark.parametrize(
    ("statement", "output"),
    [
        ("values.append(try make())", "[hello 42]\n"),
        ("values.append(string(try make()))", "[hello 42]\n"),
    ],
)
def test_tracked_list_append(tmp_path, statement, output):
    run_asan(
        tmp_path,
        f"""fn make() -> Result[string, complex]:
    return Ok(`hello {{42}}`)
fn run() -> Result[int32, complex]:
    let values: list[string] = []
    {statement}
    print(values)
    return Ok(0)
fn main() -> None:
    let _ = run()
""",
        output,
    )


@pytest.mark.parametrize("key", [1, 2])
def test_tracked_map_get_fallback(tmp_path, key):
    run_asan(
        tmp_path,
        f"""fn make() -> Result[string, complex]:
    return Ok(`hello {{42}}`)
fn run() -> Result[int32, complex]:
    let values: map[int32, string] = {{1: `stored {{7}}`}}
    let text = values.get({key}, try make())
    print(text)
    return Ok(0)
fn main() -> None:
    let _ = run()
""",
        "stored 7\n" if key == 1 else "hello 42\n",
    )


@pytest.mark.parametrize(
    ("setup", "statement", "output"),
    [
        ("let values: array[string, 1] = !['old']", "values.set(0, try make())", "[hello 42]\n"),
        ("let values: map[int32, string] = {}", "values.set(1, try make())", "{1: hello 42}\n"),
        ("let values: map[string, int32] = {}", "values.set(try make(), 1)", "{hello 42: 1}\n"),
    ],
)
def test_tracked_collection_set(tmp_path, setup, statement, output):
    run_asan(
        tmp_path,
        f"""fn make() -> Result[string, complex]:
    return Ok(`hello {{42}}`)
fn run() -> Result[int32, complex]:
    {setup}
    {statement}
    print(values)
    return Ok(0)
fn main() -> None:
    let _ = run()
""",
        output,
    )


def test_iterator_retains_tracked_string_after_map_replacement(tmp_path):
    run_asan(
        tmp_path,
        """fn main() -> Result[None, PipelineError]:
    let values: map[int32, string] = {1: `hello {42}`}
    let fallback = `fallback`
    let cursor = iter(string(values.get(1, fallback)))
    values.set(1, `replacement {7}`)
    for character in cursor:
        print(character)
    return Ok(None)
""",
        "h\ne\nl\nl\no\n \n4\n2\n",
    )


@pytest.mark.parametrize(
    ("adapter", "returns", "expression", "expected"),
    [
        ("filter", "bool", "value > minimum", "2\n"),
        ("transform", "int32", "value + minimum", "2\n3\n"),
    ],
)
def test_pipeline_retains_tracked_callback(tmp_path, adapter, returns, expression, expected):
    run_asan(
        tmp_path,
        f"""fn main() -> Result[None, PipelineError]:
    let minimum = 1
    let fallback: Callable[int32, {returns}] = lambda value: int32 -> {returns} => {expression}
    let callbacks: map[int32, Callable[int32, {returns}]] = {{1: lambda value: int32 -> {returns} => {expression}}}
    let selected = {adapter}([1, 2], match 1:
        _ => callbacks.get(1, fallback)
    )
    callbacks.set(1, fallback)
    for item in selected:
        print(item)
    return Ok(None)
""",
        expected,
    )


@pytest.mark.parametrize(
    ("source", "output"),
    [
        (
            """fn make() -> Result[list[int32], complex]:
    return Ok([1])
fn run() -> Result[int32, complex]:
    for item in len(try make())..3:
        print(item)
    return Ok(0)
fn main() -> None:
    let _ = run()
""",
            "1\n2\n",
        ),
        (
            """record Box:
    value: complex
literal boxed: Box = Box { value: $value * 1i }
fn main() -> None:
    let (box) = 2boxed
    print(box.value)
""",
            "0+2i\n",
        ),
        (
            """record Box:
    value: complex
fn keep(box: Box, value: int32) -> Box:
    return box
fn main() -> None:
    let result = reduce([1, 2], Box { value: 2i }, keep)
    match result:
        Ok(box) => print(box.value)
        _ => print(0)
""",
            "0+2i\n",
        ),
    ],
    ids=["range-bounds", "custom-record", "reduce-record"],
)
def test_review_remaining_ownership(tmp_path, source, output):
    run_asan(tmp_path, source, output)


@pytest.mark.parametrize(("stop", "output"), [(1, ""), (2, "1\n"), (3, "1\n2\n")])
def test_range_bound_temporaries_are_released_once(tmp_path, stop, output):
    run_asan(
        tmp_path,
        f"""fn make() -> Result[list[int32], complex]:
    return Ok([1])
fn run() -> Result[int32, complex]:
    for item in len(try make())..{stop}:
        print(item)
    return Ok(0)
fn main() -> None:
    let _ = run()
""",
        output,
    )


def test_custom_literal_owned_call_destructuring(tmp_path):
    run_asan(
        tmp_path,
        """record Box:
    value: complex
fn make(value: int32) -> Box:
    return Box { value: value * 1i }
literal boxed: Box = make($value)
fn main() -> None:
    let (box) = 2boxed
    print(box.value)
""",
        "0+2i\n",
    )


@pytest.mark.parametrize("seed", ["original", "make()"])
@pytest.mark.parametrize("values", ["[]", "[1, 2]"])
def test_reduce_complex_accumulator_ownership(tmp_path, seed, values):
    run_asan(
        tmp_path,
        f"""record Box:
    value: complex
fn make() -> Box:
    return Box {{ value: 2i }}
fn keep(box: Box, value: int32) -> Box:
    return box
fn main() -> None:
    let original = make()
    let values: list[int32] = {values}
    let result = reduce(values, {seed}, keep)
    match result:
        Ok(box) => print(box.value)
        _ => print(0)
    print(original.value)
""",
        "0+2i\n0+2i\n",
    )


@pytest.mark.parametrize("container", ["record", "tuple"])
@pytest.mark.parametrize("conversion", ["make($value)", "Inner { text: `hello {42}`, value: $value * 1i }"])
def test_custom_owned_record_inside_aggregate(tmp_path, container, conversion):
    statement = "let outer = Outer { item: 2boxed }\n    print(outer.item.text)"
    if container == "tuple":
        statement = "let (item,) = (2boxed,)\n    print(item.text)"
    run_asan(
        tmp_path,
        f"""record Inner:
    text: string
    value: complex
record Outer:
    item: Inner
fn make(number: int32) -> Inner:
    return Inner {{ text: `hello {{42}}`, value: number * 1i }}
literal boxed: Inner = {conversion}
fn main() -> None:
    {statement}
""",
        "hello 42\n",
    )


@pytest.mark.parametrize("seed", ["Box { value: 2i }", "make()", "original"])
def test_reduce_seed_released_when_callback_expression_fails(tmp_path, seed):
    run_asan(
        tmp_path,
        f"""record Box:
    value: complex
fn make() -> Box:
    return Box {{ value: 2i }}
fn choose() -> Result[Callable[Box, int32, Box], string]:
    return Err(`failed {{42}}`)
fn run() -> Result[int32, string]:
    let source = iter([1])
    let original = make()
    let result = reduce(source, {seed}, try choose())
    return Ok(0)
fn main() -> None:
    let _ = run()
""",
        "",
    )


@pytest.mark.parametrize(
    ("source", "output"),
    [
        (
            """record Cell:
    number: complex
class Holder:
    cell: Cell
    fn new(cell: Cell):
        self.cell = cell
fn replace(holder: Holder) -> int32:
    holder.cell := Cell { number: 3i }
    return 0
fn consume(number: complex, ignored: int32) -> None:
    print(number)
    return None
fn main() -> None:
    let holder = Holder(Cell { number: 2i })
    consume(holder.cell.number, replace(holder))
""",
            "0+2i\n",
        ),
        (
            """record Box:
    value: complex
literal boxed: Box = Box { value: $value * 1i }
fn consume(box: Box) -> int32:
    return 1
fn main() -> None:
    print(consume(2boxed))
""",
            "1\n",
        ),
        (
            """literal word: string = match $value:
    _ => `hello {42}`
fn main() -> None:
    let text = `value {1word}`
    print(text)
""",
            "value hello 42\n",
        ),
        (
            """fn choose() -> Result[Callable[string, int32, string], string]:
    return Err(`failed {42}`)
fn run() -> Result[int32, string]:
    let source = iter([1])
    let original = `hello {42}`
    let result = reduce(source, original, try choose())
    return Ok(0)
fn main() -> None:
    let _ = run()
""",
            "",
        ),
        (
            """fn fail() -> Result[int32, string]:
    return Err(`failed {9}`)
fn run(values: list[int32]) -> Result[int32, string]:
    try:
        for item in values:
            let x = try fail()
    catch Err(error):
        print(error)
    return Ok(0)
fn main() -> None:
    let _ = run([1])
""",
            "failed 9\n",
        ),
    ],
    ids=["projection-argument", "custom-raw-argument", "template-owned", "reduce-string", "loop-catch"],
)
def test_latest_review_composition(tmp_path, source, output):
    run_asan(tmp_path, source, output)


@pytest.mark.parametrize("binding", ["let text = `hello {42}`", "let (text,) = (`hello {42}`,)"])
def test_caught_error_releases_protected_binding_once(tmp_path, binding):
    run_asan(
        tmp_path,
        f"""fn fail() -> Result[int32, string]:
    return Err(`failed {{42}}`)
fn run() -> Result[int32, string]:
    try:
        {binding}
        let value = try fail()
    catch Err(error):
        print(error)
    return Ok(0)
fn main() -> None:
    let _ = run()
""",
        "failed 42\n",
    )


def test_upcast_field_argument_preserves_holder_ownership(tmp_path):
    run_asan(
        tmp_path,
        """class Base:
    value: int32 = 1
class Derived(Base):
    extra: int32 = 2
class Holder:
    item: Derived
    fn new(item: Derived):
        self.item = item
fn consume(item: Base) -> None:
    print(item.value)
    return None
fn main() -> None:
    let holder = Holder(Derived())
    consume(holder.item)
    print(holder.item.value)
""",
        "1\n1\n",
    )


def test_caught_error_in_nested_try_with_finally_releases_once(tmp_path):
    run_asan(
        tmp_path,
        """fn fail() -> Result[int32, string]:
    return Err(`failed {42}`)
fn run() -> Result[int32, string]:
    try:
        try:
            let text = `hello {42}`
            let value = try fail()
        finally:
            print(1)
    catch Err(error):
        print(error)
    return Ok(0)
fn main() -> None:
    let _ = run()
""",
        "1\nfailed 42\n",
    )


@pytest.mark.parametrize(
    ("source", "output"),
    [
        (
            """fn fail() -> Result[int32, string]:
    return Err(`failed {42}`)
fn run(values: list[int32]) -> Result[int32, string]:
    try:
        for item in values:
            try:
                let first = try fail()
            catch Err(error):
                let second = try fail()
    catch Err(error):
        print(error)
    return Ok(0)
fn main() -> None:
    let _ = run([1])
""",
            "failed 42\n",
        ),
        (
            """fn fail() -> Result[int32, string]:
    return Err(`failed {42}`)
fn run(values: list[int32]) -> Result[int32, string]:
    try:
        for item in values:
            try:
                let first = try fail()
            catch Err('other'):
                print(1)
    catch Err(error):
        print(error)
    return Ok(0)
fn main() -> None:
    let _ = run([1])
""",
            "failed 42\n",
        ),
        (
            """fn run(values: list[int32]) -> Result[int32, PipelineError]:
    try:
        for outer in values:
            for inner in iter(values):
                values.append(2)
    catch Err(error):
        print(7)
    return Ok(0)
fn main() -> None:
    let _ = run([1])
""",
            "7\n",
        ),
        (
            """fn run(values: list[int32]) -> Result[int32, string]:
    try:
        for item in values:
            return Ok(7)
    finally:
        print(9)
    return Ok(0)
fn main() -> None:
    let _ = run([1])
""",
            "9\n",
        ),
        (
            """record Box:
    text: string
    unused: Option[complex] = None
record Outer:
    item: Box
    number: int32
literal boxed: Box = Box { text: string($value) }
fn fail() -> Result[int32, string]:
    return Err(`failed {9}`)
fn run() -> Result[int32, string]:
    let outer = Outer { item: 2boxed, number: try fail() }
    return Ok(0)
fn main() -> None:
    let _ = run()
""",
            "",
        ),
        (
            """fn make() -> complex:
    return 2i
fn run() -> Result[complex, string]:
    try:
        return Ok(make())
    finally:
        print(9)
fn main() -> None:
    let _ = run()
""",
            "9\n",
        ),
    ],
    ids=["catch-forward", "unmatched", "iterator-error", "return-finally", "custom-prefix", "replace-return"],
)
def test_nonlocal_cleanup_regressions(tmp_path, source, output):
    run_asan(tmp_path, source, output)


def test_nested_finally_return_releases_loop_source(tmp_path):
    run_asan(
        tmp_path,
        """fn run(values: list[int32]) -> Result[int32, string]:
    try:
        try:
            for item in values:
                return Ok(7)
        finally:
            print(8)
    finally:
        print(9)
    return Ok(0)
fn main() -> None:
    let _ = run([1])
""",
        "8\n9\n",
    )


def test_handler_inside_loop_preserves_source_for_next_iteration(tmp_path):
    run_asan(
        tmp_path,
        """fn fail() -> Result[int32, string]:
    return Err(`failed {9}`)
fn run(values: list[int32]) -> Result[int32, string]:
    for item in values:
        try:
            let ignored = try fail()
        catch Err(error):
            print(error)
        print(item)
    print(values.len())
    return Ok(0)
fn main() -> None:
    let _ = run([1, 2])
""",
        "failed 9\n1\nfailed 9\n2\n2\n",
    )


def test_local_function_in_finally_does_not_own_outer_return(tmp_path):
    run_asan(
        tmp_path,
        """fn make() -> complex:
    return 2i
fn run() -> Result[complex, string]:
    try:
        return Ok(make())
    finally:
        fn log() -> None:
            print(1)
            return None
        log()
fn main() -> None:
    let result = run()
    match result:
        Ok(value) => print(value)
        _ => print(0)
""",
        "1\n0+2i\n",
    )


def test_lambda_in_finally_does_not_own_outer_return(tmp_path):
    run_asan(
        tmp_path,
        """fn make() -> complex:
    return 2i
fn fail() -> Result[int32, string]:
    return Err(`failed {9}`)
fn run() -> Result[complex, string]:
    try:
        return Ok(make())
    finally:
        let callback = lambda unused: int32 -> Result[int32, string] => try fail()
        let ignored = callback(0)
fn main() -> None:
    let result = run()
    match result:
        Ok(value) => print(value)
        _ => print(0)
""",
        "0+2i\n",
    )


def test_custom_aggregate_owner_transfers_after_success(tmp_path):
    run_asan(
        tmp_path,
        """record Box:
    text: string
    unused: Option[complex] = None
record Outer:
    item: Box
    number: int32
literal boxed: Box = Box { text: string($value) }
fn make() -> Result[int32, string]:
    return Ok(7)
fn run() -> Result[int32, string]:
    let outer = Outer { item: 2boxed, number: try make() }
    print(outer.item.text)
    return Ok(0)
fn main() -> None:
    let _ = run()
""",
        "2\n",
    )


def test_catch_can_read_a_binding_of_the_enclosing_block(tmp_path):
    run_asan(
        tmp_path,
        """class Cell:
    value: int32
    fn new(value: int32):
        self.value = value
fn fail() -> Result[int32, string]:
    return Err(`failed {42}`)
fn run() -> Result[int32, string]:
    let cell = Cell(42)
    try:
        let ignored = try fail()
    catch Err(error):
        print(cell.value)
    finally:
        print(cell.value)
    print(cell.value)
    return Ok(0)
fn main() -> None:
    let _ = run()
""",
        "42\n42\n42\n",
    )


def test_default_projection_survives_later_default_mutation(tmp_path):
    run_asan(
        tmp_path,
        """record Cell:
    number: complex
class Holder:
    cell: Cell
    fn new(cell: Cell):
        self.cell = cell
    fn replace() -> int32:
        self.cell := Cell { number: 3i }
        return 0
    fn read(number: complex = self.cell.number, ignored: int32 = self.replace()) -> None:
        print(number)
        return None
fn main() -> None:
    let holder = Holder(Cell { number: 2i })
    holder.read()
""",
        "0+2i\n",
    )


def test_comparison_releases_raw_operand_owners(tmp_path):
    run_asan(
        tmp_path,
        """fn make() -> complex:
    return 2i
fn main() -> None:
    let result: Result[tuple[complex], string] = Ok((2i,))
    print(result == Ok((make(),)))
""",
        "true\n",
    )
