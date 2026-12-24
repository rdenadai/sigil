"""Protocol conversion coverage for docs/examples/02-intermediate/18-destructuring.sl."""

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_asan

pytestmark = [pytest.mark.e2e, E2E_SKIP]


@pytest.mark.parametrize(("item", "expected"), [("Dimensions { length: 1 }", "1\n"), ("None", "0\n")])
def test_assignment_converts_optional_record_to_protocol_in_map(tmp_path, item, expected):
    run_asan(
        tmp_path,
        f"""protocol Sized:
    length: int32
record Dimensions:
    length: int32
fn main() -> None:
    let item: Option[Dimensions] = {item}
    let source = {{1: item}}
    let target: map[int32, Option[Sized]] = {{}}
    (target,) := (source,)
    let selected = target.get(1, None)
    print(selected?.length ?? 0)
""",
        expected,
    )


@pytest.mark.parametrize(("item", "expected"), [("Dimensions { length: 1 }", "1\n"), ("None", "0\n")])
def test_assignment_converts_nested_optional_record_to_protocol(tmp_path, item, expected):
    run_asan(
        tmp_path,
        f"""protocol Sized:
    length: int32
record Dimensions:
    length: int32
fn main() -> None:
    let item: Option[Option[Dimensions]] = {item}
    let source = {{1: item}}
    let target: map[int32, Option[Option[Sized]]] = {{}}
    (target,) := (source,)
    let outer = target.get(1, None)
    let inner = outer ?? None
    print(inner?.length ?? 0)
""",
        expected,
    )


@pytest.mark.parametrize(("value", "expected"), [("Ok(Dimensions { length: 1 })", "1\n"), ("Err(7)", "7\n")])
def test_assignment_converts_result_record_to_protocol(tmp_path, value, expected):
    run_asan(
        tmp_path,
        f"""protocol Sized:
    length: int32
record Dimensions:
    length: int32
fn main() -> None:
    let item: Result[Dimensions, int32] = {value}
    let source = {{1: item}}
    let target: map[int32, Result[Sized, int32]] = {{}}
    (target,) := (source,)
    let selected = target.get(1, Err(0))
    match selected:
        Ok(result) => print(result.length)
        Err(error) => print(error)
        _ => print(0)
""",
        expected,
    )


def test_assignment_converts_direct_result_record_to_protocol(tmp_path):
    run_asan(
        tmp_path,
        """protocol Sized:
    length: int32
record Dimensions:
    length: int32
fn main() -> None:
    let item: Result[Dimensions, int32] = Ok(Dimensions { length: 1 })
    let target: Result[Sized, int32] = Err(0)
    (target,) := (item,)
    match target:
        Ok(result) => print(result.length)
        Err(error) => print(error)
        _ => print(0)
""",
        "1\n",
    )


def test_assignment_converts_error_record_to_protocol(tmp_path):
    run_asan(
        tmp_path,
        """protocol Sized:
    length: int32
record Dimensions:
    length: int32
fn main() -> None:
    let item: Result[int32, Dimensions] = Err(Dimensions { length: 1 })
    let source = {1: item}
    let target: map[int32, Result[int32, Sized]] = {}
    (target,) := (source,)
    match target.get(1, Ok(0)):
        Ok(result) => print(result)
        Err(error) => print(error.length)
        _ => print(0)
""",
        "1\n",
    )


def test_assignment_preserves_borrowed_result_error_string(tmp_path):
    run_asan(
        tmp_path,
        """protocol Sized:
    length: int32
record Dimensions:
    length: int32
fn main() -> None:
    let item: Result[Dimensions, string] = Err(`failed {7}`)
    let source = {1: item}
    let target: map[int32, Result[Sized, string]] = {}
    (target,) := (source,)
    match source.get(1, item):
        Ok(result) => print(result.length)
        Err(error) => print(error)
        _ => print(0)
""",
        "failed 7\n",
    )


@pytest.mark.parametrize("success", [True, False])
def test_result_retype_preserves_existing_protocol_payload(tmp_path, success):
    source_type = "Result[Sized, Dimensions]" if success else "Result[Dimensions, Sized]"
    value = "Ok(protocol_value)" if success else "Err(protocol_value)"
    run_asan(
        tmp_path,
        f"""protocol Sized:
    length: int32
record Dimensions:
    length: int32
fn main() -> None:
    let protocol_value: Sized = Dimensions {{ length: 1 }}
    let item: {source_type} = {value}
    let source = {{1: item}}
    let target: map[int32, Result[Sized, Sized]] = {{}}
    (target,) := (source,)
    match target.get(1, Ok(protocol_value)):
        Ok(result) => print(result.length)
        Err(error) => print(error.length)
        _ => print(0)
""",
        "1\n",
    )


@pytest.mark.parametrize("key", [1, 2])
def test_map_get_converts_result_default_to_protocol(tmp_path, key):
    run_asan(
        tmp_path,
        f"""protocol Sized:
    length: int32
record Dimensions:
    length: int32
fn main() -> None:
    let protocol_value: Sized = Dimensions {{ length: 1 }}
    let item: Result[Sized, Dimensions] = Err(Dimensions {{ length: 7 }})
    let source = {{1: item}}
    let target: map[int32, Result[Sized, Sized]] = {{}}
    (target,) := (source,)
    match target.get({key}, item):
        Ok(result) => print(result.length)
        Err(error) => print(error.length)
        _ => print(0)
""",
        "7\n",
    )


def test_result_retype_preserves_borrowed_record_payload(tmp_path):
    run_asan(
        tmp_path,
        """protocol Sized:
    length: int32
record Dimensions:
    length: int32
record Fault:
    detail: string
fn main() -> None:
    let item: Result[Dimensions, Fault] = Err(Fault { detail: `failure {7}` })
    let source = {1: item}
    let target: map[int32, Result[Sized, Fault]] = {}
    (target,) := (source,)
    match source.get(1, item):
        Ok(value) => print(value.length)
        Err(error) => print(error.detail)
        _ => print(0)
""",
        "failure 7\n",
    )
