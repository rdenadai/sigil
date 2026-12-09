"""Ownership regressions for docs/examples/02-intermediate/18-destructuring.sl."""

import shutil
import sys

import pytest

from tests.e2e.native_harness import E2E_SKIP
from tests.e2e.native_harness import run_asan
from tests.e2e.native_harness import run_program

pytestmark = [
    pytest.mark.e2e,
    E2E_SKIP,
    pytest.mark.skipif(
        sys.platform != "linux" or shutil.which("opt") is None, reason="Linux and LLVM opt required for ASan"
    ),
]


def assert_finally_rejected(tmp_path, source, message):
    result = run_program(tmp_path, source)
    assert result.returncode != 0
    assert message in result.stderr


@pytest.mark.parametrize("handled", [False, True])
def test_pending_return_lifetime_during_finally_error(tmp_path, handled):
    finalizer = "let ignored = try fail()"
    if handled:
        finalizer = "try:\n            let ignored = try fail()\n        catch Err(error):\n            print(error)"
    runner = run_asan if handled else assert_finally_rejected
    runner(
        tmp_path,
        f"""fn make() -> complex:
    return 2i
fn fail() -> Result[int32, string]:
    return Err(`failed {{9}}`)
fn run() -> Result[complex, string]:
    try:
        return Ok(make())
    finally:
        {finalizer}
fn main() -> None:
    let result = run()
    match result:
        Ok(value) => print(value)
        Err(error) => print(error)
        _ => print(0)
""",
        "failed 9\n0+2i\n" if handled else "try in finally requires an exhaustive catch",
    )


def test_finally_return_is_rejected(tmp_path):
    assert_finally_rejected(
        tmp_path,
        """fn fail() -> Result[int32, string]:
    return Err(`failed {42}`)
fn run() -> Result[int32, string]:
    try:
        let value = try fail()
    finally:
        return Ok(7)
    return Ok(0)
fn main() -> None:
    run()
""",
        "return is not allowed inside finally",
    )


def test_finally_uncaught_error_is_rejected(tmp_path):
    assert_finally_rejected(
        tmp_path,
        """fn first() -> Result[int32, string]:
    return Err(`old {1}`)
fn second() -> Result[int32, string]:
    return Err(`new {2}`)
fn run() -> Result[int32, string]:
    try:
        let value = try first()
    finally:
        let ignored = try second()
    return Ok(0)
fn main() -> None:
    let result = run()
    match result:
        Err(error) => print(error)
        _ => print(0)
""",
        "try in finally requires an exhaustive catch",
    )


@pytest.mark.parametrize("body", ["print(item)", "print(item)\n        break", "print(item)\n        continue"])
def test_loop_releases_owned_string_element(tmp_path, body):
    run_asan(
        tmp_path,
        f"""fn main() -> None:
    for item in [`hello {{42}}`]:
        {body}
""",
        "hello 42\n",
    )


def test_return_through_inner_finally_releases_loop_source(tmp_path):
    run_asan(
        tmp_path,
        """fn run(values: list[int32]) -> Result[int32, string]:
    try:
        for item in values:
            try:
                return Ok(7)
            finally:
                print(item)
    finally:
        print(9)
    return Ok(0)
fn main() -> None:
    run([42])
""",
        "42\n9\n",
    )


def test_return_through_finally_releases_string_item(tmp_path):
    run_asan(
        tmp_path,
        """fn run(values: list[string]) -> Result[int32, string]:
    try:
        for item in values:
            try:
                return Ok(7)
            finally:
                print(item)
    finally:
        print(9)
    return Ok(0)
fn main() -> None:
    run([`hello {42}`])
""",
        "hello 42\n9\n",
    )


@pytest.mark.parametrize("option", ["None", "2i"])
@pytest.mark.parametrize("import_line,constructor", [("from state import Box, Holder", "Holder"), ("import state", "state.Holder")])
def test_imported_constructor_releases_record_default(tmp_path, option, import_line, constructor):
    (tmp_path / "state.sl").write_text(f"""export record Box:
    text: string
    unused: Option[complex] = None
fn make() -> Box:
    return Box {{ text: `hello {{42}}`, unused: {option} }}
fn label() -> string:
    return `label {{7}}`
export class Holder:
    pub box: Box = make()
    pub label: string = label()
    pub fn show() -> None:
        print(self.box.text)
        print(self.label)
""")
    run_asan(
        tmp_path,
        f"""{import_line}
fn main() -> None:
    let holder = {constructor}()
    holder.show()
""",
        "hello 42\nlabel 7\n",
    )


def test_uncaught_error_inside_finally_catch_is_rejected(tmp_path):
    assert_finally_rejected(
        tmp_path,
        """fn fail() -> Result[int32, string]:
    return Err(`failed {42}`)
fn run() -> Result[string, string]:
    try:
        return Ok(`pending {7}`)
    finally:
        try:
            let value = try fail()
        catch Err(error):
            let value = try fail()
fn main() -> None:
    let result = run()
    match result:
        Err(error) => print(error)
        _ => print(0)
""",
        "try in finally requires an exhaustive catch",
    )


@pytest.mark.parametrize("exit_statement", ["break", "continue"])
def test_finally_loop_exit_releases_pending_return(tmp_path, exit_statement):
    run_asan(
        tmp_path,
        f"""fn run() -> Result[string, string]:
    for item in [1]:
        try:
            return Ok(`pending {{7}}`)
        finally:
            {exit_statement}
    return Ok(`done {{42}}`)
fn main() -> None:
    let result = run()
    match result:
        Ok(value) => print(value)
        _ => print(0)
""",
        "done 42\n",
    )


def test_inner_loop_exit_preserves_pending_return(tmp_path):
    run_asan(
        tmp_path,
        """fn run() -> Result[string, string]:
    try:
        return Ok(`pending {7}`)
    finally:
        for item in [1]:
            break
fn main() -> None:
    let result = run()
    match result:
        Ok(value) => print(value)
        _ => print(0)
""",
        "pending 7\n",
    )


@pytest.mark.parametrize("exit_statement", ["break", "continue"])
def test_finally_loop_exit_releases_pending_error(tmp_path, exit_statement):
    run_asan(
        tmp_path,
        f"""fn fail() -> Result[int32, string]:
    return Err(`failed {{7}}`)
fn run() -> Result[int32, string]:
    for item in [1]:
        try:
            let ignored = try fail()
        finally:
            {exit_statement}
    return Ok(42)
fn main() -> None:
    let result = run()
    match result:
        Ok(value) => print(value)
        _ => print(0)
""",
        "42\n",
    )


def test_protocol_assignment_keeps_match_result_alive(tmp_path):
    run_asan(
        tmp_path,
        """protocol Text:
    text: string
class Box:
    text: string
    fn new(text: string):
        self.text = text
fn main() -> None:
    let box = Box(`old {1}`)
    let view: Text = box
    view.text := match true:
        _ => `new {42}`
    print(box.text)
""",
        "new 42\n",
    )


def test_protocol_assignment_replaces_complex_record(tmp_path):
    run_asan(tmp_path, """record Cell:
    number: complex
protocol View:
    cell: Cell
class Holder:
    cell: Cell
    fn new(cell: Cell):
        self.cell = cell
fn main() -> None:
    let holder = Holder(Cell { number: 2i })
    let view: View = holder
    view.cell := Cell { number: 3i }
    print(holder.cell.number)
""", "0+3i\n")


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        ("let values = consume(any(1, 2), match true:\n        _ => `hello {42}`\n    )\n    print(values)", "any(1, 2)\n"),
        ("let values = any(match true:\n        _ => `hello {42}`\n    )\n    print(values)", "any('hello 42')\n"),
        ("print(match true:\n        _ => any(1, 2)\n    )", "any(1, 2)\n"),
    ],
)
def test_junction_consumes_match_result_once(tmp_path, body, expected):
    run_asan(
        tmp_path,
        f"""fn consume(number: int32, text: string) -> int32:
    return number
fn main() -> None:
    {body}
""",
        expected,
    )


def test_reduce_releases_complex_accumulator_on_source_mutation(tmp_path):
    run_asan(
        tmp_path,
        """record Box:
    value: complex
fn main() -> None:
    let values: list[int32] = [1, 2]
    fn change(box: Box, value: int32) -> Box:
        values.append(3)
        return Box { value: 3i }
    let result = reduce(values, Box { value: 2i }, change)
    match result:
        Err(error) => print('mutated')
        _ => print('unexpected')
""",
        "mutated\n",
    )


def test_print_releases_owned_string_literal(tmp_path):
    run_asan(tmp_path, "fn main() -> None:\n    print('hello')\n", "hello\n")


def test_constructor_preserves_owned_match_default(tmp_path):
    run_asan(tmp_path, """class Holder:
    pub text: string = match true:
        _ => `hello {42}`
    number: int32
    fn new(number: int32):
        self.number = number
fn main() -> None:
    let holder = Holder(7)
    print(holder.text)
""", "hello 42\n")


def test_junction_discarded_write_keeps_record_field_alive(tmp_path):
    run_asan(tmp_path, """record Cell:
    values: list[int32]
    unused: Option[complex] = None
class Holder:
    pub cell: Cell
    fn new(cell: Cell):
        self.cell = cell
fn make() -> Cell:
    return Cell { values: [2] }
fn main() -> None:
    let holder = Holder(make())
    let group = any(holder)
    group.cell := make()
    print(holder.cell.values)
""", "[2]\n")


def test_match_upcast_preserves_owned_lookup(tmp_path):
    run_asan(tmp_path, """class Base:
    pub number: int32 = 1
class Derived(Base):
    pub other: int32 = 2
fn main() -> None:
    let values: map[int32, Derived] = {1: Derived()}
    let result: Base = match true:
        _ => values.get(1, Derived())
    print(result.number)
""", "1\n")


def test_match_assignment_subject_survives_guard_error(tmp_path):
    run_asan(tmp_path, """fn fail() -> Result[bool, int32]:
    return Err(9)
fn run() -> Result[int32, int32]:
    let values: list[int32] = [1]
    try:
        match (values := [2]):
            selected if try fail() => print(0)
            _ => print(1)
    catch Err(error):
        print(values)
    return Ok(0)
fn main() -> None:
    run()
""", "[2]\n")


@pytest.mark.parametrize(("condition", "expected"), [("true", "1\n[2]\n"), ("false", "0\n[2]\n")])
def test_match_assignment_subject_survives_guard_paths(tmp_path, condition, expected):
    run_asan(tmp_path, f"""fn main() -> None:
    let values: list[int32] = [1]
    match (values := [2]):
        selected if {condition} => print(1)
        _ => print(0)
    print(values)
""", expected)


@pytest.mark.parametrize(("left", "expected"), [(3, "false\n"), (1, "9\ntrue\n")])
def test_numeric_comparison_chain_cleans_managed_lookup(tmp_path, left, expected):
    run_asan(tmp_path, f"""fn later() -> int32:
    print(9)
    return 3
fn main() -> None:
    let values: map[int32, string] = {{1: `{{2}}`}}
    print({left} < int32(values.get(1, '0')) < later())
""", expected)


@pytest.mark.parametrize("exit_statement", ["break", "continue"])
def test_cancelled_loop_exit_preserves_outer_pending_return(tmp_path, exit_statement):
    run_asan(tmp_path, f"""fn fail() -> Result[int32, int32]:
    return Err(9)
fn run() -> Result[int32, int32]:
    for item in [1]:
        try:
            return Ok(7)
        finally:
            try:
                try:
                    {exit_statement}
                finally:
                    let ignored = try fail()
            catch Err(error):
                print(error)
    return Ok(0)
fn main() -> None:
    let result = run()
    match result:
        Ok(value) => print(value)
        _ => print(0)
""", "9\n7\n")


def test_match_junction_collapsed_to_bool_releases_once(tmp_path):
    run_asan(
        tmp_path,
        """fn main() -> None:
    let selected: bool = match true:
        _ => any(false, true)
    print(selected)
""",
        "true\n",
    )


def test_inner_return_in_finally_is_rejected_with_pending_return(tmp_path):
    assert_finally_rejected(
        tmp_path,
        """fn run() -> Result[int32, string]:
    try:
        return Ok(7)
    finally:
        for item in [1]:
            try:
                return Ok(42)
            finally:
                break
    return Ok(0)
fn main() -> None:
    let result = run()
    match result:
        Ok(value) => print(value)
        _ => print(0)
""",
        "return is not allowed inside finally",
    )


def test_inner_return_in_finally_is_rejected_with_pending_error(tmp_path):
    assert_finally_rejected(
        tmp_path,
        """fn fail() -> Result[int32, string]:
    return Err(`outer {7}`)
fn run() -> Result[int32, string]:
    try:
        let ignored = try fail()
    finally:
        for item in [1]:
            try:
                return Ok(42)
            finally:
                break
    return Ok(0)
fn main() -> None:
    let result = run()
    match result:
        Err(error) => print(error)
        _ => print(0)
""",
        "return is not allowed inside finally",
    )


def test_record_pattern_on_temporary_receiver(tmp_path):
    run_asan(
        tmp_path,
        """record Cell:
    number: complex
class Holder:
    cell: Cell
    fn new(cell: Cell):
        self.cell = cell
fn make() -> Holder:
    return Holder(Cell { number: 2i })
fn main() -> None:
    let Cell { number } = make().cell
    print(number)
""",
        "0+2i\n",
    )


def test_iterator_loop_in_finally_is_rejected(tmp_path):
    assert_finally_rejected(
        tmp_path,
        """fn run() -> Result[string, PipelineError]:
    let values = [1, 2]
    try:
        return Ok(`pending {7}`)
    finally:
        for item in iter(values):
            values.append(3)
fn main() -> None:
    let result = run()
    match result:
        Err(error) => print(1)
        _ => print(0)
""",
        "Iterator loops are not allowed inside finally",
    )


def test_imported_generic_method_returns_generic_record(tmp_path):
    (tmp_path / "state.sl").write_text("""export record Box[T]:
    value: T
export class Factory:
    pub fn wrap[T](value: T) -> Box[T]:
        return Box[T] { value: value }
""")
    run_asan(
        tmp_path,
        """import state
fn main() -> None:
    let factory = state.Factory()
    let box = factory.wrap(2i)
    print(box.value)
""",
        "0+2i\n",
    )


def test_imported_generic_method_destructures_private_record(tmp_path):
    (tmp_path / "state.sl").write_text("""record Box[T]:
    value: T
export class Factory:
    pub fn get[T](value: T) -> T:
        let Box { value: item } = Box[T] { value: value }
        return item
""")
    run_asan(tmp_path, """import state
fn main() -> None:
    let factory = state.Factory()
    print(factory.get(42))
""", "42\n")


def test_imported_generic_record_inside_specialized_function(tmp_path):
    (tmp_path / "state.sl").write_text("""export record Box[T]:
    value: T
export fn make[T](value: T) -> Box[T]:
    return Box[T] { value: value }
""")
    run_asan(
        tmp_path,
        """from state import Box, make
fn unwrap[T](value: T) -> T:
    let Box { value: inner } = make(value)
    return inner
fn main() -> None:
    let value = unwrap(`hello {42}`)
    print(value)
""",
        "hello 42\n",
    )


@pytest.mark.parametrize("discard", [False, True])
def test_owned_tuple_rest_transfer(tmp_path, discard):
    binding = "let (first, ..._) = make()" if discard else "let (first, ...rest) = make()"
    remaining = "" if discard else "    let (second, text) = rest\n    print(second)\n    print(text)\n"
    expected = "0+2i\n" if discard else "0+2i\n0+3i\nhello 42\n"
    run_asan(
        tmp_path,
        f"""fn make() -> tuple[complex, complex, string]:
    return (2i, 3i, `hello {{42}}`)
fn main() -> None:
    {binding}
    print(first)
{remaining}""",
        expected,
    )


def test_owned_record_pattern_transfers_one_field_and_releases_rest(tmp_path):
    run_asan(
        tmp_path,
        """record Cell:
    value: complex
    unused: complex
fn make() -> Cell:
    return Cell { value: 2i, unused: 3i }
fn main() -> None:
    let Cell { value } = make()
    print(value)
""",
        "0+2i\n",
    )


@pytest.mark.parametrize("expression", ["match true:\n        _ => make()", "try make_result()"])
def test_owned_record_forwarding_transfers_selected_field(tmp_path, expression):
    run_asan(tmp_path, f"""record Cell:
    value: complex
    unused: complex
fn make() -> Cell:
    return Cell {{ value: 2i, unused: 3i }}
fn make_result() -> Result[Cell, string]:
    return Ok(make())
fn run() -> Result[int32, string]:
    let Cell {{ value }} = {expression}
    print(value)
    return Ok(0)
fn main() -> None:
    run()
""", "0+2i\n")


def test_discarded_record_assignment_preserves_field(tmp_path):
    run_asan(tmp_path, """record Cell:
    first: complex
    second: complex
fn main() -> None:
    let cell = Cell { first: 1i, second: 2i }
    cell := Cell { first: 3i, second: 4i }
    print(cell.first)
    print(cell.second)
""", "0+3i\n0+4i\n")


def test_variadic_tuple_binding_retains_frozen_values(tmp_path):
    run_asan(tmp_path, """fn main() -> Result[None, PipelineError]:
    let source: list[int32] = [1]
    let values: tuple[list[int32], ...] = (source,)
    let (alias) = values
    source.append(2)
    for value in iter(alias):
        print(value)
    return Ok(None)
""", "[1]\n")


def test_caught_error_before_destructuring_on_later_iteration(tmp_path):
    run_asan(tmp_path, """fn step(i: int32) -> Result[int32, int32]:
    if i == 0:
        return Ok(0)
    return Err(1)
fn run() -> Result[int32, int32]:
    for i in 0..2:
        try:
            let ignored = try step(i)
            let (text,) = (`value {i}`,)
        catch Err(e):
            print(e)
    return Ok(0)
fn main() -> None:
    run()
""", "1\n")


def test_protocol_complex_assignment_result_survives(tmp_path):
    run_asan(tmp_path, """protocol View:
    value: complex
class Holder:
    value: complex
    fn new(value: complex):
        self.value = value
fn make() -> complex:
    return 2i
fn main() -> None:
    let holder = Holder(1i)
    let view: View = holder
    print((view.value := make()))
    print(holder.value)
""", "0+2i\n0+2i\n")


def test_identity_string_cast_binding_survives_reassignment(tmp_path):
    run_asan(tmp_path, """fn main() -> None:
    let text = `name {7}`
    let (copy) = string(text)
    text := `changed {8}`
    print(copy)
""", "name 7\n")


@pytest.mark.parametrize("exit_statement", ["break", "continue"])
def test_catch_loop_exit_runs_finally(tmp_path, exit_statement):
    run_asan(tmp_path, f"""fn fail() -> Result[int32, int32]:
    return Err(1)
fn run() -> Result[int32, int32]:
    for i in 0..1:
        try:
            let n = try fail()
        catch Err(e):
            {exit_statement}
        finally:
            print(2)
    return Ok(0)
fn main() -> None:
    run()
""", "2\n")


def test_match_lifts_borrowed_string_to_option(tmp_path):
    run_asan(tmp_path, """fn run(value: string) -> Option[string]:
    return match true:
        true => value
        _ => None
fn main() -> None:
    let text = `hello {42}`
    let result = run(text)
    print(text)
""", "hello 42\n")


def test_false_loop_condition_releases_match_value(tmp_path):
    run_asan(tmp_path, """fn run() -> int32:
    loop (match true:
        _ => 2i
    ) == 3i:
        print(1)
    return 0
fn main() -> None:
    print(run())
""", "0\n")


def test_try_transfers_owned_complex_error(tmp_path):
    run_asan(tmp_path, """fn fail() -> Result[int32, complex]:
    return Err(2i)
fn run() -> Result[int32, complex]:
    let value = try fail()
    return Ok(value)
fn main() -> None:
    let result = run()
    match result:
        Err(error) => print(error)
        _ => print(0)
""", "0+2i\n")


def test_imported_record_name_does_not_collide_with_local_generic(tmp_path):
    (tmp_path / "model.sl").write_text("""record Cell:
    value: int32
export fn answer() -> int32:
    return 42
""")
    run_asan(tmp_path, """from model import answer
record Cell[T]:
    value: T
fn main() -> None:
    print(answer())
""", "42\n")


def test_imported_generic_class_method_discovers_local_record_layout(tmp_path):
    (tmp_path / "model.sl").write_text("""record Box[T]:
    value: T
export class Factory[T]:
    pub fn get(value: T) -> T:
        let Box { value: item } = Box[T] { value: value }
        return item
""")
    run_asan(tmp_path, """import model
fn main() -> None:
    print(model.Factory[int32]().get(42))
""", "42\n")
