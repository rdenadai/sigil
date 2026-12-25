"""Ownership regressions for docs/examples/02-intermediate/18-destructuring.sl."""

import pytest
import shutil
import sys

from tests.e2e.native_harness import E2E_SKIP, run_program
from tests.e2e.native_harness import run_asan

pytestmark = [pytest.mark.e2e, E2E_SKIP]


def test_grouped_complex_literal_does_not_free_stack(tmp_path):
    result = run_program(
        tmp_path,
        """fn main() -> None:
    let (value) = 2i
    let (_) = 3i
    print(value)
""",
        capture_native_output=True,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == "0+2i\n"


def test_try_borrowed_complex_result_survives_destructuring(tmp_path):
    result = run_program(
        tmp_path,
        """fn run() -> Result[int32, string]:
    let result: Result[tuple[complex], string] = Ok((2i,))
    let (value,) = try result
    print(value)
    return Ok(0)
fn main() -> None:
    let _ = run()
""",
        capture_native_output=True,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == "0+2i\n"


def test_record_with_tracked_tuple_temporary_keeps_binding_alive(tmp_path):
    result = run_program(
        tmp_path,
        """record Box:
    pair: tuple[complex, string]
fn make() -> tuple[complex, string]:
    return (2i, `hello {42}`)
fn main() -> None:
    let Box { pair: (_, text) } = Box { pair: make() }
    print(text)
""",
        capture_native_output=True,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == "hello 42\n"


def test_result_ownership_does_not_snapshot_mutable_success(tmp_path):
    result = run_program(
        tmp_path,
        """record Failure:
    value: complex
fn main() -> int32:
    let values: list[int32] = [1]
    let wrapped: Result[list[int32], Failure] = Ok(values)
    values.append(2)
    let selected = match wrapped:
        Ok(items) => items
        _ => [9]
    return int32(selected.len())
""",
    )
    assert result.returncode == 2, result.stderr


@pytest.mark.skipif(
    sys.platform != "linux" or shutil.which("opt") is None, reason="Linux and LLVM opt required for ASan"
)
@pytest.mark.parametrize(
    ("source", "expected"),
    [
        (
            """fn fail() -> Result[int32, string]:
    return Err(`bad {42}`)
fn run() -> Result[int32, string]:
    let ((text,), ignored) = ((`hello {42}`,), try fail())
    return Ok(0)
fn main() -> None:
    let _ = run()
""",
            "",
        ),
        (
            """record Box:
    value: complex
fn main() -> None:
    let identity: Callable[Box, Box] = lambda box: Box -> Box => box
    let original = Box { value: 2i }
    let copied = identity(original)
    print(copied.value)
""",
            "0+2i\n",
        ),
        (
            """record Box:
    text: string
    unused: Option[complex] = None
class Holder:
    item: Box
    fn new(item: Box):
        self.item = item
fn main() -> None:
    let operation = lambda holder: Holder -> Box => holder.item
    let holder = Holder(Box { text: `hello {42}` })
    let value = operation(holder)
    print(value.text)
""",
            "hello 42\n",
        ),
        (
            """fn make() -> Result[string, complex]:
    return Ok(`hello {42}`)
fn run() -> Result[string, complex]:
    return Ok(string(try make()))
fn main() -> None:
    let result = run()
    match result:
        Ok(text) => print(text)
        _ => print(0)
""",
            "hello 42\n",
        ),
        (
            """fn make() -> Result[string, complex]:
    return Ok(`hello {42}`)
fn main() -> None:
    let operation: Callable[int32, Result[string, complex]] = lambda value: int32 -> Result[string, complex] => Ok(string(try make()))
    let result = operation(0)
    match result:
        Ok(text) => print(text)
        _ => print(0)
""",
            "hello 42\n",
        ),
        (
            """fn make() -> complex:
    return 2i
fn main() -> None:
    let value: tuple[Option[tuple[complex]], int32] = ((make(),), 0)
""",
            "",
        ),
        (
            """record Holder:
    value: tuple[complex]
    number: int32
fn make() -> complex:
    return 3i
fn fail() -> Result[int32, string]:
    return Err(`failed {7}`)
fn run() -> Result[int32, string]:
    let holder = Holder { value: (make(),), number: try fail() }
    return Ok(1)
fn main() -> None:
    let _ = run()
""",
            "",
        ),
        (
            """fn make() -> complex:
    return 2i
fn main() -> None:
    let ((value,), _) = ((make(),), 0)
    print(value)
""",
            "0+2i\n",
        ),
        (
            """record Inner:
    text: string
    unused: Option[complex] = None
record Outer:
    item: Inner
class Holder:
    item: Inner
    fn new(item: Inner):
        self.item = item
fn wrap(holder: Holder) -> Outer:
    return Outer { item: holder.item }
fn main() -> None:
    let holder = Holder(Inner { text: `hello {42}` })
    let value = wrap(holder)
""",
            "",
        ),
        (
            """record Inner:
    text: string
    unused: Option[complex] = None
record Outer:
    item: Inner
class Holder:
    item: Inner
    fn new(item: Inner):
        self.item = item
fn main() -> None:
    let holder = Holder(Inner { text: `hello {42}` })
    let value = Outer { item: holder.item }
    print(value.item.text)
""",
            "hello 42\n",
        ),
        (
            """fn make() -> complex:
    return 2i
fn fail() -> Result[int32, string]:
    return Err(`bad {42}`)
fn run() -> Result[int32, string]:
    let pair = ((make(),), try fail())
    return Ok(0)
fn main() -> None:
    let _ = run()
""",
            "",
        ),
        (
            """fn make() -> Result[string, complex]:
    return Ok(`hello {42}`)
fn run(flag: bool) -> Result[int32, complex]:
    let number = match flag:
        true if len(try make()) == 0 => 1
        _ => 2
    return Ok(number)
fn main() -> None:
    let _ = run(true)
""",
            "",
        ),
        (
            """fn make() -> Result[string, complex]:
    return Ok(`hello {42}`)
fn main() -> None:
    let operation: Callable[int32, Result[string, complex]] = lambda value: int32 -> Result[string, complex] => try make()
    let result = operation(0)
""",
            "",
        ),
        (
            """fn make() -> Result[string, complex]:
    return Ok(`hello {42}`)
fn run(flag: bool) -> Result[int32, complex]:
    match flag:
        true => try make()
        _ => `fallback {1}`
    return Ok(0)
fn main() -> None:
    let _ = run(true)
    let _ = run(false)
""",
            "",
        ),
        (
            """fn choose() -> Result[string, string]:
    try:
        return match true:
            true => Ok(`hello {42}`)
            _ => Ok(`other {1}`)
    finally:
        print(1)
fn main() -> None:
    let value = choose()
    match value:
        Ok(text) => print(text)
        _ => print(0)
""",
            "1\nhello 42\n",
        ),
        (
            """let values: list[int32] = match true:
    true => [42]
    _ => [0]
fn main() -> None:
    print(len(values))
""",
            "1\n",
        ),
        (
            """fn make() -> Result[string, complex]:
    return Ok(`hello {42}`)
fn main() -> None:
    let value = match make():
        Ok(text) => text
        _ => `other {1}`
    print(value)
""",
            "hello 42\n",
        ),
        (
            """record Box:
    text: string
    unused: Option[complex] = None
class Holder:
    box: Box
    fn new(box: Box):
        self.box = box
fn main() -> None:
    let holder = Holder(Box { text: `hello {42}` })
    let (text) = holder.box.text
    print(text)
""",
            "hello 42\n",
        ),
        (
            """record Box:
    text: string
    unused: Option[complex] = None
class Holder:
    box: Box
    fn new(box: Box):
        self.box = box
fn wrap(holder: Holder) -> Result[Box, int32]:
    return Ok(holder.box)
fn main() -> None:
    let holder = Holder(Box { text: `hello {42}` })
    let result = wrap(holder)
""",
            "",
        ),
        (
            """fn make() -> Result[string, complex]:
    return Ok(`hello {42}`)
fn run(flag: bool) -> Result[string, complex]:
    try:
        return match flag:
            true => Ok(try make())
            _ => Ok(`other {1}`)
    finally:
        print(1)
fn main() -> None:
    let first = run(true)
    let second = run(false)
    match first:
        Ok(text) => print(text)
        _ => print(0)
    match second:
        Ok(text) => print(text)
        _ => print(0)
""",
            "1\n1\nhello 42\nother 1\n",
        ),
        (
            """fn make() -> Result[string, complex]:
    return Ok(`hello {42}`)
fn run(flag: bool) -> Result[int32, complex]:
    let text = match flag:
        true => try make()
        _ => `fallback {1}`
    print(text)
    return Ok(0)
fn main() -> None:
    let _ = run(true)
    let _ = run(false)
""",
            "hello 42\nfallback 1\n",
        ),
        (
            """fn fetch() -> Result[Option[tuple[int32, string]], complex]:
    return Ok((1, `hello {42}`))
fn run() -> Result[int32, complex]:
    let value: Option[tuple[complex, string]] = try fetch()
    return Ok(0)
fn main() -> None:
    let _ = run()
""",
            "",
        ),
        (
            """record Inner:
    values: list[int32]
    ignored: Option[complex] = None
fn make() -> Inner:
    return Inner { values: [42] }
record Outer:
    item: Inner = make()
fn main() -> None:
    let box = Outer {}
    print(box.item.values)
""",
            "[42]\n",
        ),
        (
            """record Box:
    text: string
fn make() -> Result[string, complex]:
    return Ok(`hello {42}`)
fn run() -> Result[int32, complex]:
    let box = Box { text: try make() }
    print(box.text)
    return Ok(0)
fn main() -> None:
    let _ = run()
""",
            "hello 42\n",
        ),
        (
            """record Box:
    pair: tuple[complex, list[int32]]
    number: int32
fn make() -> Result[tuple[complex, list[int32]], string]:
    return Ok((2i, [1]))
fn fail() -> Result[int32, string]:
    return Err(`bad {42}`)
fn run() -> Result[int32, string]:
    let box = Box { pair: try make(), number: try fail() }
    return Ok(0)
fn main() -> None:
    let _ = run()
""",
            "",
        ),
        (
            """fn make() -> Result[Option[int32], complex]:
    let number: Option[int32] = 1
    return Ok(number)
fn run() -> Result[int32, complex]:
    let value: Option[complex] = try make()
    return Ok(0)
fn main() -> None:
    let _ = run()
""",
            "",
        ),
        (
            """fn main() -> None:
    let result: Result[Option[complex], int32] = Ok(2i)
    let selected = match result:
        Ok(value) => 1
        _ => 0
    print(selected)
    match result:
        Ok(value) => print(1)
        _ => print(0)
""",
            "1\n1\n",
        ),
        (
            """fn make() -> complex:
    return 2i
fn main() -> None:
    let nested = (([1], make()),)
""",
            "",
        ),
        (
            """fn make() -> tuple[list[int32], complex]:
    return ([1], 2i)
fn fail() -> Result[int32, string]:
    return Err(`bad {42}`)
fn attempt() -> Result[None, string]:
    let (kept, ignored) = (make(), try fail())
    return Ok(None)
fn main() -> None:
    let _ = attempt()
""",
            "",
        ),
        (
            """fn make() -> Result[string, complex]:
    return Ok(`hello {42}`)
fn run() -> Result[int32, complex]:
    let values: list[string] = [try make()]
    print(values.len())
    return Ok(0)
fn main() -> None:
    let _ = run()
""",
            "1\n",
        ),
        (
            """class Box:
    text: string
    fn new(text: string):
        self.text = text
fn make() -> Result[string, complex]:
    return Ok(`hello {42}`)
fn run() -> Result[int32, complex]:
    let box = Box(`old {1}`)
    box.text := try make()
    print(box.text)
    return Ok(0)
fn main() -> None:
    let _ = run()
""",
            "hello 42\n",
        ),
        (
            """fn make() -> Result[string, complex]:
    return Ok(`hello {42}`)
fn run() -> Result[int32, complex]:
    let value: string = try Ok(try make())
    print(value)
    return Ok(0)
fn main() -> None:
    let _ = run()
""",
            "hello 42\n",
        ),
        (
            """fn make() -> Result[Option[string], complex]:
    let text: Option[string] = `hello {42}`
    return Ok(text)
fn run() -> Result[int32, complex]:
    let value: Option[Option[string]] = try make()
    return Ok(0)
fn main() -> None:
    let _ = run()
""",
            "",
        ),
        (
            """record Failure:
    value: complex
fn make() -> Result[int32, Failure]:
    return Ok(1)
fn main() -> None:
    let value: Result[complex, Failure] = make()
    match value:
        Ok(number) => print(number)
        _ => print(0)
""",
            "1+0i\n",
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
        return Ok(0i)
    finally:
        print(1)
fn main() -> None:
    let first = run(false)
    let second = run(true)
    match first:
        Ok(value) => print(value)
        _ => print(0)
    match second:
        Ok(value) => print(value)
        _ => print(0)
""",
            "1\n1\n0+3i\n0+2i\n",
        ),
        (
            """fn fetch() -> Result[string, complex]:
    return Ok(`hello {42}`)
fn run() -> Result[int32, complex]:
    let text = `old {0}`
    text := try fetch()
    print(text)
    return Ok(0)
fn main() -> None:
    let _ = run()
""",
            "hello 42\n",
        ),
        (
            """let text: string = 'old'
fn fetch() -> Result[string, complex]:
    return Ok(`hello {42}`)
fn run() -> Result[int32, complex]:
    text := try fetch()
    print(text)
    return Ok(0)
fn main() -> None:
    let _ = run()
""",
            "hello 42\n",
        ),
        (
            """fn fetch() -> Result[string, complex]:
    return Ok(`hello {42}`)
fn run() -> Result[int32, complex]:
    let text: Option[string] = try fetch()
    return Ok(0)
fn main() -> None:
    let _ = run()
""",
            "",
        ),
        (
            """fn fetch() -> Result[list[int32], complex]:
    return Ok([42])
fn run() -> Result[int32, complex]:
    print(try fetch())
    return Ok(0)
fn main() -> None:
    let _ = run()
""",
            "[42]\n",
        ),
        (
            """fn fetch() -> Result[list[int32], complex]:
    return Ok([42])
fn run() -> Result[int32, complex]:
    print(len(try fetch()))
    return Ok(0)
fn main() -> None:
    let _ = run()
""",
            "1\n",
        ),
        (
            """fn make() -> Result[Result[complex, string], string]:
    return Ok(Ok(2i))
fn relay() -> Result[Option[complex], string]:
    return try make()
fn main() -> None:
    let _ = relay()
""",
            "",
        ),
        (
            """fn make() -> Result[Result[complex, string], string]:
    return Ok(Ok(2i))
fn relay() -> Result[Option[complex], string]:
    try:
        return try make()
    finally:
        print(1)
fn main() -> None:
    let _ = relay()
""",
            "1\n",
        ),
        (
            """fn make() -> complex:
    return 2i
fn run() -> None:
    if make() == make():
        print(1)
    return None
fn main() -> None:
    let _ = run()
""",
            "1\n",
        ),
        (
            """fn make() -> complex:
    return 2i
fn main() -> None:
    let (value, _) = (make(), 0)
    print(value)
""",
            "0+2i\n",
        ),
        (
            """fn make() -> complex:
    return 2i
fn main() -> None:
    let value = (make(),)
""",
            "",
        ),
        (
            """fn make() -> tuple[list[int32], complex]:
    return ([1], 2i)
fn main() -> None:
    let (inner,) = (make(),)
    let (values, number) = inner
    print(values.len())
    print(number)
""",
            "1\n0+2i\n",
        ),
        (
            """fn make() -> Result[string, complex]:
    return Ok(`hello {42}`)
fn run() -> Result[int32, complex]:
    let pair = (try make(), 2i)
    return Ok(0)
fn main() -> None:
    let _ = run()
""",
            "",
        ),
        (
            """record Box:
    value: complex
fn main() -> None:
    let original: Result[Box, string] = Ok(Box { value: 2i })
    match original:
        Ok(item) if true => print(item.value)
        _ => print(0)
""",
            "0+2i\n",
        ),
        (
            """record Box:
    value: complex
fn main() -> None:
    let original: Result[Box, string] = Ok(Box { value: 2i })
    match original:
        Ok(item) if false => print(item.value)
        _ => print(1)
""",
            "1\n",
        ),
        (
            """record Failure:
    value: complex
fn main() -> None:
    let values: list[int32] = [1]
    let wrapped: Result[list[int32], Failure] = Ok(values)
    values.append(2)
    let selected = match wrapped:
        Ok(items) => items
        _ => [9]
    print(selected.len())
""",
            "2\n",
        ),
    ],
)
def test_tracked_try_value_consumers_with_asan(tmp_path, source, expected):
    run_asan(tmp_path, source, expected)


@pytest.mark.skipif(
    sys.platform != "linux" or shutil.which("opt") is None, reason="Linux and LLVM opt required for ASan"
)
def test_exported_managed_binding_with_asan(tmp_path):
    (tmp_path / "state.sl").write_text("""module state
fn values() -> tuple[string, int32]:
    return (`hello {42}`, 1)
export let (text, _) = values()
""")
    run_asan(
        tmp_path,
        """from state import text
fn main() -> None:
    print(text)
""",
        "hello 42\n",
    )


@pytest.mark.skipif(
    sys.platform != "linux" or shutil.which("opt") is None, reason="Linux and LLVM opt required for ASan"
)
def test_const_destructuring_preserves_managed_values(tmp_path):
    run_asan(
        tmp_path,
        """record Box:
    text: string
fn make() -> tuple[Box, int32]:
    return (Box { text: `hello {42}` }, 7)
fn main() -> None:
    const (Box { text }, value) = make()
    print(text)
    print(value)
""",
        "hello 42\n7\n",
    )


@pytest.mark.skipif(
    sys.platform != "linux" or shutil.which("opt") is None, reason="Linux and LLVM opt required for ASan"
)
def test_exported_destructured_const_imports_with_asan(tmp_path):
    (tmp_path / "state.sl").write_text("export const (text, number) = (`hello {42}`, 7)\n")
    run_asan(
        tmp_path,
        """from state import text, number
fn main() -> None:
    print(text)
    print(number)
""",
        "hello 42\n7\n",
    )
