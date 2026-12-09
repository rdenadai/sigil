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


@pytest.mark.parametrize("abort", [False, True])
def test_record_rest_complex_and_string_effect_result(tmp_path, abort):
    handler = (
        "abort 0"
        if abort
        else "let first = resume Config { host: text, number: complex(1.0, 2.0), count: 3 }\n"
        "            let second = resume Config { host: text, number: complex(4.0, 5.0), count: 6 }\n"
        "            return first + second"
    )
    run_asan(
        tmp_path,
        f"""record Config:
    host: string
    number: complex
    count: int32
record Rest:
    number: complex
    count: int32
effect Choice:
    fn pick() -> Config:
        ...
fn choose() -> int32 & {{Choice}}:
    let Config {{ host, ...rest: Rest }} = perform Choice.pick()
    print(host)
    print(rest.number)
    return rest.count
fn main() -> None:
    let text: string = `hello {{1}}`
    let result: int32 = handle choose():
        effect Choice.pick():
            {handler}
    print(result)
""",
        "0\n" if abort else "hello 1\n1+2i\nhello 1\n4+5i\n9\n",
    )


def test_record_rest_complex_and_list_effect_result(tmp_path):
    run_asan(
        tmp_path,
        """record Config:
    number: complex
    values: list[int32]
record Rest:
    values: list[int32]
effect Choice:
    fn pick() -> Config:
        ...
fn choose() -> int32 & {Choice}:
    let Config { number, ...rest: Rest } = perform Choice.pick()
    print(number)
    print(rest.values.len())
    return 7
fn main() -> None:
    let values: list[int32] = [7]
    let result: int32 = handle choose():
        effect Choice.pick():
            let first = resume Config { number: complex(1.0, 2.0), values: values }
            let second = resume Config { number: complex(3.0, 4.0), values: values }
            return first + second
    print(result)
""",
        "1+2i\n1\n3+4i\n1\n14\n",
    )


@pytest.mark.parametrize(
    ("kind", "literal"),
    [("list[int32]", "[7]"), ("set[int32]", "{1, 2}"), ("map[string, int32]", "{'a': 1}")],
)
def test_tuple_rest_complex_and_list_effect_result(tmp_path, kind, literal):
    run_asan(
        tmp_path,
        f"""effect Choice:
    fn pick() -> tuple[complex, {kind}, int32]:
        ...
fn choose() -> int32 & {{Choice}}:
    let (number, ...rest) = perform Choice.pick()
    print(number)
    return 7
fn main() -> None:
    let values: {kind} = {literal}
    let result: int32 = handle choose():
        effect Choice.pick():
            let first = resume (complex(1.0, 2.0), values, 1)
            let second = resume (complex(3.0, 4.0), values, 2)
            return first + second
    print(result)
""",
        "1+2i\n3+4i\n14\n",
    )


def test_record_rest_captured_across_later_effect(tmp_path):
    run_asan(
        tmp_path,
        """record Config:
    host: string
    values: list[int32]
record Rest:
    values: list[int32]
effect Choice:
    fn pick() -> int32:
        ...
fn choose() -> int32 & {Choice}:
    let source = Config { host: `host {1}`, values: [7] }
    let Config { host, ...rest: Rest } = source
    let value = perform Choice.pick()
    print(rest.values.len())
    return value
fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick():
            let first = resume 1
            let second = resume 2
            return first + second
    print(result)
""",
        "1\n1\n3\n",
    )


def test_tuple_rest_captured_across_later_effect(tmp_path):
    run_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...
fn choose() -> int32 & {Choice}:
    let values: list[int32] = [7]
    let (number, ...rest) = (complex(1.0, 2.0), values, 4)
    let value = perform Choice.pick()
    let (remaining, count) = rest
    print(remaining.len())
    return value + count
fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick():
            let first = resume 1
            let second = resume 2
            return first + second
    print(result)
""",
        "1\n1\n11\n",
    )


@pytest.mark.parametrize(
    ("kind", "literal"),
    [("set[int32]", "{1, 2}"), ("map[string, int32]", "{'a': 1}")],
)
def test_record_rest_complex_and_collection_effect_result(tmp_path, kind, literal):
    run_asan(
        tmp_path,
        f"""record Config:
    number: complex
    values: {kind}
record Rest:
    values: {kind}
effect Choice:
    fn pick() -> Config:
        ...
fn choose() -> int32 & {{Choice}}:
    let Config {{ number, ...rest: Rest }} = perform Choice.pick()
    print(number)
    return 7
fn main() -> None:
    let values: {kind} = {literal}
    let result: int32 = handle choose():
        effect Choice.pick():
            let first = resume Config {{ number: complex(1.0, 2.0), values: values }}
            let second = resume Config {{ number: complex(3.0, 4.0), values: values }}
            return first + second
    print(result)
""",
        "1+2i\n3+4i\n14\n",
    )


def test_record_rest_complex_and_optional_string_effect_result(tmp_path):
    run_asan(
        tmp_path,
        """record Config:
    number: complex
    text: Option[string]
record Rest:
    text: Option[string]
effect Choice:
    fn pick() -> Config:
        ...
fn choose() -> int32 & {Choice}:
    let Config { number, ...rest: Rest } = perform Choice.pick()
    print(number)
    print(rest.text ?? 'missing')
    return 7
fn main() -> None:
    let text: string = `text {1}`
    let result: int32 = handle choose():
        effect Choice.pick():
            let first = resume Config { number: complex(1.0, 2.0), text: text }
            let second = resume Config { number: complex(3.0, 4.0), text: None }
            return first + second
    print(result)
""",
        "1+2i\ntext 1\n3+4i\nmissing\n14\n",
    )


def test_tuple_rest_complex_and_optional_string_effect_result(tmp_path):
    run_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> tuple[complex, Option[string]]:
        ...
fn choose() -> int32 & {Choice}:
    let (number, ...rest) = perform Choice.pick()
    print(number)
    return 7
fn main() -> None:
    let text: Option[string] = `text {1}`
    let result: int32 = handle choose():
        effect Choice.pick():
            let first = resume (complex(1.0, 2.0), text)
            let second = resume (complex(3.0, 4.0), None)
            return first + second
    print(result)
""",
        "1+2i\n3+4i\n14\n",
    )


def test_tuple_resume_coerces_integer_members(tmp_path):
    run_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> tuple[int64, int64]:
        ...
fn choose() -> int32 & {Choice}:
    let (first, second) = perform Choice.pick()
    print(first)
    print(second)
    return 1
fn main() -> None:
    let number: int32 = -7
    let result: int32 = handle choose():
        effect Choice.pick() => resume (number, 3)
    print(result)
""",
        "-7\n3\n1\n",
    )


@pytest.mark.parametrize(
    ("kind", "literal"),
    [("list[int32]", "[7]"), ("set[int32]", "{1, 2}"), ("map[string, int32]", "{'a': 1}")],
)
def test_record_rest_complex_and_optional_list_effect_result(tmp_path, kind, literal):
    run_asan(
        tmp_path,
        f"""record Config:
    number: complex
    values: Option[{kind}]
record Rest:
    values: Option[{kind}]
effect Choice:
    fn pick() -> Config:
        ...
fn choose() -> int32 & {{Choice}}:
    let Config {{ number, ...rest: Rest }} = perform Choice.pick()
    print(number)
    return 7
fn main() -> None:
    let values: Option[{kind}] = {literal}
    let result: int32 = handle choose():
        effect Choice.pick():
            let first = resume Config {{ number: complex(1.0, 2.0), values: values }}
            let second = resume Config {{ number: complex(3.0, 4.0), values: None }}
            return first + second
    print(result)
""",
        "1+2i\n3+4i\n14\n",
    )


@pytest.mark.parametrize(
    ("kind", "literal"),
    [("list[int32]", "[7]"), ("set[int32]", "{1, 2}"), ("map[string, int32]", "{'a': 1}")],
)
def test_tuple_rest_complex_and_optional_collection_effect_result(tmp_path, kind, literal):
    run_asan(
        tmp_path,
        f"""effect Choice:
    fn pick() -> tuple[complex, Option[{kind}]]:
        ...
fn choose() -> int32 & {{Choice}}:
    let (number, ...rest) = perform Choice.pick()
    print(number)
    return 7
fn main() -> None:
    let values: Option[{kind}] = {literal}
    let result: int32 = handle choose():
        effect Choice.pick():
            let first = resume (complex(1.0, 2.0), values)
            let second = resume (complex(3.0, 4.0), None)
            return first + second
    print(result)
""",
        "1+2i\n3+4i\n14\n",
    )


@pytest.mark.parametrize(
    ("kind", "literal"),
    [("union[int32, string]", "`text {1}`"), ("union[int32, complex]", "complex(8.0, 9.0)")],
)
def test_record_rest_complex_and_optional_union_effect_result(tmp_path, kind, literal):
    run_asan(
        tmp_path,
        f"""record Config:
    number: complex
    value: Option[{kind}]
record Rest:
    value: Option[{kind}]
effect Choice:
    fn pick() -> Config:
        ...
fn choose() -> int32 & {{Choice}}:
    let Config {{ number, ...rest: Rest }} = perform Choice.pick()
    print(number)
    return 7
fn main() -> None:
    let value: {kind} = {literal}
    let result: int32 = handle choose():
        effect Choice.pick():
            let first = resume Config {{ number: complex(1.0, 2.0), value: value }}
            let second = resume Config {{ number: complex(3.0, 4.0), value: None }}
            return first + second
    print(result)
""",
        "1+2i\n3+4i\n14\n",
    )


@pytest.mark.parametrize(
    ("kind", "literal"),
    [("union[int32, string]", "`text {1}`"), ("union[int32, complex]", "complex(8.0, 9.0)")],
)
def test_tuple_rest_complex_and_optional_union_effect_result(tmp_path, kind, literal):
    run_asan(
        tmp_path,
        f"""effect Choice:
    fn pick() -> tuple[complex, Option[{kind}]]:
        ...
fn choose() -> int32 & {{Choice}}:
    let (number, ...rest) = perform Choice.pick()
    print(number)
    return 7
fn main() -> None:
    let value: {kind} = {literal}
    let result: int32 = handle choose():
        effect Choice.pick():
            let first = resume (complex(1.0, 2.0), value)
            let second = resume (complex(3.0, 4.0), None)
            return first + second
    print(result)
""",
        "1+2i\n3+4i\n14\n",
    )


@pytest.mark.parametrize(("kind", "value"), [("int32", "4"), ("bool", "true"), ("float64", "2.5")])
def test_tuple_rest_complex_and_optional_scalar_effect_result(tmp_path, kind, value):
    run_asan(
        tmp_path,
        f"""effect Choice:
    fn pick() -> tuple[complex, Option[{kind}]]:
        ...
fn choose() -> int32 & {{Choice}}:
    let (number, ...rest) = perform Choice.pick()
    print(number)
    return 7
fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick():
            let first = resume (complex(1.0, 2.0), {value})
            let second = resume (complex(3.0, 4.0), None)
            return first + second
    print(result)
""",
        "1+2i\n3+4i\n14\n",
    )


@pytest.mark.parametrize(("kind", "value"), [("int32", "4"), ("bool", "true"), ("float64", "2.5")])
def test_record_rest_complex_and_optional_scalar_effect_result(tmp_path, kind, value):
    run_asan(
        tmp_path,
        f"""record Config:
    number: complex
    value: Option[{kind}]
record Rest:
    value: Option[{kind}]
effect Choice:
    fn pick() -> Config:
        ...
fn choose() -> int32 & {{Choice}}:
    let Config {{ number, ...rest: Rest }} = perform Choice.pick()
    print(number)
    return 7
fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick():
            let first = resume Config {{ number: complex(1.0, 2.0), value: {value} }}
            let second = resume Config {{ number: complex(3.0, 4.0), value: None }}
            return first + second
    print(result)
""",
        "1+2i\n3+4i\n14\n",
    )


def test_tuple_rest_nested_optional_complex_effect_result(tmp_path):
    run_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> tuple[complex, Option[Option[complex]]]:
        ...
fn choose() -> int32 & {Choice}:
    let (number, ...rest) = perform Choice.pick()
    print(number)
    return 7
fn main() -> None:
    let nested: Option[Option[complex]] = complex(8.0, 9.0)
    let result: int32 = handle choose():
        effect Choice.pick():
            let first = resume (complex(1.0, 2.0), nested)
            let second = resume (complex(3.0, 4.0), None)
            return first + second
    print(result)
""",
        "1+2i\n3+4i\n14\n",
    )


@pytest.mark.parametrize("abort", [False, True])
def test_record_rest_nested_optional_complex_effect_result(tmp_path, abort):
    handler = (
        "abort 0"
        if abort
        else "let first = resume Config { number: complex(1.0, 2.0), value: nested }\n"
        "            let second = resume Config { number: complex(3.0, 4.0), value: None }\n"
        "            return first + second"
    )
    run_asan(
        tmp_path,
        f"""record Config:
    number: complex
    value: Option[Option[complex]]
record Rest:
    value: Option[Option[complex]]
effect Choice:
    fn pick() -> Config:
        ...
fn choose() -> int32 & {{Choice}}:
    let Config {{ number, ...rest: Rest }} = perform Choice.pick()
    print(number)
    return 7
fn main() -> None:
    let nested: Option[Option[complex]] = complex(8.0, 9.0)
    let result: int32 = handle choose():
        effect Choice.pick():
            {handler}
    print(result)
""",
        "0\n" if abort else "1+2i\n3+4i\n14\n",
    )


@pytest.mark.parametrize("abort", [False, True])
def test_record_rest_complex_and_result_effect_result(tmp_path, abort):
    handler = (
        "abort 0"
        if abort
        else "let first = resume Config { number: complex(1.0, 2.0), value: ok }\n"
        "            let second = resume Config { number: complex(3.0, 4.0), value: error }\n"
        "            return first + second"
    )
    run_asan(
        tmp_path,
        f"""record Config:
    number: complex
    value: Result[complex, string]
record Rest:
    value: Result[complex, string]
effect Choice:
    fn pick() -> Config:
        ...
fn choose() -> int32 & {{Choice}}:
    let Config {{ number, ...rest: Rest }} = perform Choice.pick()
    print(number)
    return 7
fn main() -> None:
    let ok: Result[complex, string] = Ok(complex(8.0, 9.0))
    let error: Result[complex, string] = Err(`error {{1}}`)
    let result: int32 = handle choose():
        effect Choice.pick():
            {handler}
    print(result)
""",
        "0\n" if abort else "1+2i\n3+4i\n14\n",
    )


def test_tuple_rest_complex_and_result_effect_result(tmp_path):
    run_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> tuple[complex, Result[complex, string]]:
        ...
fn choose() -> int32 & {Choice}:
    let (number, ...rest) = perform Choice.pick()
    print(number)
    return 7
fn main() -> None:
    let ok: Result[complex, string] = Ok(complex(8.0, 9.0))
    let error: Result[complex, string] = Err(`error {1}`)
    let result: int32 = handle choose():
        effect Choice.pick():
            let first = resume (complex(1.0, 2.0), ok)
            let second = resume (complex(3.0, 4.0), error)
            return first + second
    print(result)
""",
        "1+2i\n3+4i\n14\n",
    )


@pytest.mark.parametrize(("text", "expected"), [("None", "one\ntwo\n14\n"), ("'present'", "present\n7\n")])
def test_record_rest_optional_field_with_effectful_fallback(tmp_path, text, expected):
    run_asan(
        tmp_path,
        f"""record Config:
    number: complex
    text: Option[string]
record Rest:
    text: Option[string]
effect Choice:
    fn pick() -> string:
        ...
fn choose() -> int32 & {{Choice}}:
    let source = Config {{ number: complex(1.0, 2.0), text: {text} }}
    let Config {{ number, ...rest: Rest }} = source
    let value = rest.text ?? perform Choice.pick()
    print(value)
    return 7
fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick():
            let first = resume 'one'
            let second = resume 'two'
            return first + second
    print(result)
""",
        expected,
    )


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
