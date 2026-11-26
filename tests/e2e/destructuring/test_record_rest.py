"""Record rest coverage for docs/examples/02-intermediate/18-destructuring.sl."""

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


def test_record_rest_projects_owned_fields_without_defaults(tmp_path):
    run_asan(
        tmp_path,
        """record Config:
    host: string
    port: int32
    label: string
record Settings:
    port: int32
    label: string
fn make() -> Config:
    return Config { host: `host {1}`, port: 42, label: `label {2}` }
fn main() -> None:
    let Config { host, ...rest: Settings } = make()
    print(host)
    print(rest.port)
    print(rest.label)
""",
        "host 1\n42\nlabel 2\n",
    )


def test_record_rest_in_match_preserves_value_after_binding_cleanup(tmp_path):
    run_asan(
        tmp_path,
        """record Config:
    host: string
    port: int32
record Settings:
    port: int32
fn main() -> None:
    let source = Config { host: `host {1}`, port: 42 }
    let selected = match source:
        Config { host, ...rest: Settings } => rest
        _ => Settings { port: 0 }
    print(selected.port)
    print(source.host)
""",
        "42\nhost 1\n",
    )


def test_record_rest_never_evaluates_destination_defaults(tmp_path):
    run_asan(
        tmp_path,
        """fn default_port() -> int32:
    print(99)
    return 0
record Config:
    host: string
    port: int32
record Settings:
    port: int32 = default_port()
fn main() -> None:
    const Config { host, ...rest: Settings } = Config { host: `host {1}`, port: 42 }
    print(host)
    print(rest.port)
""",
        "host 1\n42\n",
    )


def test_record_rest_in_generic_function(tmp_path):
    run_asan(
        tmp_path,
        """record Source[T]:
    first: int32
    second: T
record Tail[T]:
    second: T
fn project[T](value: Source[T]) -> Tail[T]:
    let Source { first, ...rest: Tail[T] } = value
    return rest
fn main() -> None:
    let source = Source[string] { first: 1, second: `hello {42}` }
    let result = project(source)
    print(result.second)
""",
        "hello 42\n",
    )


def test_record_rest_discard_and_assignment(tmp_path):
    run_asan(
        tmp_path,
        """record Source:
    number: int32
    label: string
record Tail:
    label: string
fn main() -> None:
    let number = 0
    let tail = Tail { label: `old {1}` }
    Source { number, ...tail: Tail } := Source { number: 42, label: `new {2}` }
    print(number)
    print(tail.label)
    let Source { number: copy, ..._ } = Source { number: 7, label: `discard {3}` }
    print(copy)
""",
        "42\nnew 2\n7\n",
    )


def test_record_rest_or_pattern_selects_matching_arm(tmp_path):
    run_asan(
        tmp_path,
        """record Source:
    tag: int32
    label: string
record Tail:
    label: string
fn main() -> None:
    let source = Source { tag: 2, label: `hello {42}` }
    match source:
        Source { tag: 1, ...rest: Tail } or Source { tag: 2, ...rest: Tail } => print(rest.label)
        _ => print(0)
""",
        "hello 42\n",
    )


def test_record_rest_nested_in_list_or_pattern(tmp_path):
    run_asan(
        tmp_path,
        """record Source:
    tag: int32
    label: string
record Tail:
    label: string
fn main() -> None:
    let values = [Source { tag: 2, label: `hello {42}` }]
    match values:
        [Source { tag: 1, ...rest: Tail }] or [Source { tag: 2, ...rest: Tail }] => print(rest.label)
        _ => print(0)
""",
        "hello 42\n",
    )


@pytest.mark.parametrize("constructor", ["Ok", "Err"])
def test_record_rest_inside_result_or_pattern(tmp_path, constructor):
    run_asan(
        tmp_path,
        f"""record Source:
    label: string
fn main() -> None:
    let result: Result[Source, Source] = {constructor}(Source {{ label: `hello {{42}}` }})
    match result:
        Ok(Source {{ ...rest: Source }}) or Err(Source {{ ...rest: Source }}) => print(rest.label)
        _ => print(0)
""",
        "hello 42\n",
    )


def test_record_rest_nested_in_or_alternative(tmp_path):
    run_asan(
        tmp_path,
        """record Data:
    tag: int32
    value: int32
record Tail:
    value: int32
record Wrap:
    item: Data
fn main() -> None:
    let value = Wrap { item: Data { tag: 2, value: 9 } }
    match value:
        Wrap { item: Data { tag: 1, ...rest: Tail } or Data { tag: 2, ...rest: Tail } } or Wrap { item: Data { tag: 3, ...rest: Tail } } => print(rest.value)
        _ => print(0)
""",
        "9\n",
    )


def test_record_or_binds_nested_result_payload(tmp_path):
    run_asan(
        tmp_path,
        """record Box:
    result: Result[int32, int32]
fn main() -> None:
    let box = Box { result: Err(7) }
    match box:
        Box { result: Ok(value) } or Box { result: Err(value) } => print(value)
        _ => print(0)
""",
        "7\n",
    )


def test_record_rest_projects_by_name_when_destination_fields_are_reordered(tmp_path):
    run_asan(
        tmp_path,
        """record Source:
    ignored: int32
    label: string
    count: int32
record Tail:
    count: int32
    label: string
fn main() -> None:
    let Source { ignored, ...tail: Tail } = Source { ignored: 0, label: `value {2}`, count: 42 }
    print(tail.label)
    print(tail.count)
""",
        "value 2\n42\n",
    )
