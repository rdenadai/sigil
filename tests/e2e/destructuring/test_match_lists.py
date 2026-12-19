"""Sequence pattern coverage for docs/examples/02-intermediate/18-destructuring.sl."""

import shutil
import sys

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_asan


@pytest.mark.parametrize("abort", [False, True])
def test_match_rest_spread_with_effectful_element(tmp_path, abort):
    handler = (
        "abort 0"
        if abort
        else "let first = resume 'one'\n            let second = resume 'two'\n            return first + second"
    )
    run_asan(
        tmp_path,
        f"""effect Choice:
    fn pick() -> string:
        ...
fn choose() -> int32 & {{Choice}}:
    let values: list[string] = [`first {{1}}`, `second {{2}}`]
    let count = match values:
        [head, ...tail] => len([...tail, perform Choice.pick()])
        _ => 0
    return count
fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick():
            {handler}
    print(result)
""",
        "0\n" if abort else "4\n",
    )


def test_match_rest_spread_with_effectful_source(tmp_path):
    run_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> list[string]:
        ...
fn choose() -> int32 & {Choice}:
    let values: list[string] = [`first {1}`, `second {2}`]
    let count = match values:
        [head, ...tail] => len([...perform Choice.pick(), ...tail])
        _ => 0
    return count
fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick():
            let first = resume ['one']
            let second = resume ['two', 'three']
            return first + second
    print(result)
""",
        "5\n",
    )


@pytest.mark.parametrize("abort", [False, True])
def test_match_record_rest_spread_with_effectful_override(tmp_path, abort):
    handler = (
        "abort 0"
        if abort
        else "let first = resume 1\n            let second = resume 2\n            return first + second"
    )
    run_asan(
        tmp_path,
        f"""record Config:
    host: string
    port: int32
record Rest:
    port: int32
effect Choice:
    fn pick() -> int32:
        ...
fn choose() -> int32 & {{Choice}}:
    let source = Config {{ host: `host {{1}}`, port: 10 }}
    let selected = match source:
        Config {{ host, ...rest: Rest }} => Config {{ ...source, port: perform Choice.pick() }}
        _ => source
    print(selected.host)
    return selected.port
fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick():
            {handler}
    print(result)
""",
        "0\n" if abort else "host 1\nhost 1\n3\n",
    )


def test_match_record_rest_spread_with_effectful_source(tmp_path):
    run_asan(
        tmp_path,
        """record Config:
    host: string
    port: int32
record Rest:
    port: int32
effect Choice:
    fn pick() -> Config:
        ...
fn choose() -> int32 & {Choice}:
    let source = Config { host: `source {1}`, port: 10 }
    let selected = match source:
        Config { host, ...rest: Rest } => Config { ...perform Choice.pick(), port: rest.port }
        _ => source
    print(selected.host)
    return selected.port
fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick():
            let first = resume Config { host: `first {1}`, port: 1 }
            let second = resume Config { host: `second {2}`, port: 2 }
            return first + second
    print(result)
""",
        "first 1\nsecond 2\n20\n",
    )


def test_match_record_rest_spread_with_effectful_guard(tmp_path):
    run_asan(
        tmp_path,
        """record Config:
    host: string
    port: int32
record Rest:
    port: int32
effect Choice:
    fn pick() -> int32:
        ...
fn choose() -> int32 & {Choice}:
    let source = Config { host: `host {1}`, port: 10 }
    let selected = match source:
        Config { host, ...rest: Rest } if perform Choice.pick() > 0 => Config { ...source, port: perform Choice.pick() }
        _ => source
    print(selected.host)
    return selected.port
fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick():
            let first = resume 1
            let second = resume 2
            return first + second
    print(result)
""",
        "host 1\nhost 1\nhost 1\nhost 1\n6\n",
    )


@pytest.mark.parametrize(("receiver", "expected"), [("Box()", "5\n"), ("None", "0\n")])
def test_match_rest_optional_call_with_effectful_argument(tmp_path, receiver, expected):
    run_asan(
        tmp_path,
        f"""effect Choice:
    fn pick() -> int32:
        ...
class Box:
    pub fn select(self, value: int32) -> int32:
        return value
fn choose(box: Option[Box]) -> int32 & {{Choice}}:
    let values: list[int32] = [1, 2]
    return match values:
        [head, ...tail] => box?.select(perform Choice.pick() + len(tail)) ?? 0
        _ => 0
fn main() -> None:
    let result: int32 = handle choose({receiver}):
        effect Choice.pick():
            let first = resume 1
            let second = resume 2
            return first + second
    print(result)
""",
        expected,
    )


@pytest.mark.parametrize(("receiver", "expected"), [("Box()", "5\n"), ("None", "3\n")])
def test_match_rest_optional_call_with_effectful_fallback(tmp_path, receiver, expected):
    run_asan(
        tmp_path,
        f"""effect Choice:
    fn pick() -> int32:
        ...
class Box:
    pub fn select(self, value: int32) -> int32:
        return value
fn choose(box: Option[Box]) -> int32 & {{Choice}}:
    let values: list[int32] = [1, 2]
    return match values:
        [head, ...tail] => box?.select(perform Choice.pick() + len(tail)) ?? perform Choice.pick()
        _ => 0
fn main() -> None:
    let result: int32 = handle choose({receiver}):
        effect Choice.pick():
            let first = resume 1
            let second = resume 2
            return first + second
    print(result)
""",
        expected,
    )


def test_match_rest_returns_effectful_string(tmp_path):
    run_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> string:
        ...
fn choose() -> string & {Choice}:
    let values: list[string] = [`first {1}`, `second {2}`]
    return match values:
        [head, ...tail] => perform Choice.pick()
        _ => 'empty'
fn main() -> None:
    let result: string = handle choose():
        effect Choice.pick():
            let first = resume `one {1}`
            let second = resume `two {2}`
            return second
    print(result)
""",
        "two 2\n",
    )


def test_match_rest_returns_effectful_complex(tmp_path):
    run_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> complex:
        ...
fn choose() -> complex & {Choice}:
    let values: list[string] = [`first {1}`, `second {2}`]
    return match values:
        [head, ...tail] => perform Choice.pick()
        _ => complex(0.0, 0.0)
fn main() -> None:
    let result: complex = handle choose():
        effect Choice.pick():
            let first = resume complex(1.0, 2.0)
            let second = resume complex(3.0, 4.0)
            return second
    print(result)
""",
        "3+4i\n",
    )


def test_match_effectful_guard_returns_effectful_complex(tmp_path):
    run_asan(
        tmp_path,
        """effect Choice:
    fn guard() -> bool:
        ...
    fn pick() -> complex:
        ...
fn choose() -> complex & {Choice}:
    let values: list[string] = [`first {1}`, `second {2}`]
    return match values:
        [head, ...tail] if perform Choice.guard() => perform Choice.pick()
        _ => complex(0.0, 0.0)
fn main() -> None:
    let result: complex = handle choose():
        effect Choice.guard():
            let first = resume true
            let second = resume true
            return second
        effect Choice.pick():
            let first = resume complex(1.0, 2.0)
            let second = resume complex(3.0, 4.0)
            return second
    print(result)
""",
        "3+4i\n",
    )


@pytest.mark.parametrize("abort", [False, True])
def test_match_rest_nested_tuple_effect_result(tmp_path, abort):
    handler = (
        "abort 0"
        if abort
        else "let first = resume (complex(1.0, 2.0), (complex(3.0, 4.0), text))\n"
        "            let second = resume (complex(5.0, 6.0), (complex(7.0, 8.0), text))\n"
        "            return first + second"
    )
    run_asan(
        tmp_path,
        f"""effect Choice:
    fn pick() -> tuple[complex, tuple[complex, string]]:
        ...
fn choose() -> int32 & {{Choice}}:
    let values: list[int32] = [1, 2]
    let selected = match values:
        [head, ...tail] => perform Choice.pick()
        _ => (complex(0.0, 0.0), (complex(0.0, 0.0), 'empty'))
    let (number, (other, text)) = selected
    print(number)
    print(other)
    print(text)
    return 7
fn main() -> None:
    let text: string = `text {{1}}`
    let result: int32 = handle choose():
        effect Choice.pick():
            {handler}
    print(result)
""",
        "0\n" if abort else "1+2i\n3+4i\ntext 1\n5+6i\n7+8i\ntext 1\n14\n",
    )


def test_match_rest_nested_record_effect_result(tmp_path):
    run_asan(
        tmp_path,
        """record Box:
    number: complex
    text: string
effect Choice:
    fn pick() -> tuple[complex, Box]:
        ...
fn choose() -> int32 & {Choice}:
    let values: list[int32] = [1, 2]
    let selected = match values:
        [head, ...tail] => perform Choice.pick()
        _ => (complex(0.0, 0.0), Box { number: complex(0.0, 0.0), text: 'empty' })
    let (number, box) = selected
    print(number)
    print(box.number)
    print(box.text)
    return 7
fn main() -> None:
    let text: string = `text {1}`
    let first_box = Box { number: complex(3.0, 4.0), text: text }
    let result: int32 = handle choose():
        effect Choice.pick():
            let first = resume (complex(1.0, 2.0), first_box)
            let second = resume (complex(5.0, 6.0), Box { number: complex(7.0, 8.0), text: text })
            return first + second
    print(result)
""",
        "1+2i\n3+4i\ntext 1\n5+6i\n7+8i\ntext 1\n14\n",
    )


def test_match_rest_record_with_nested_record_effect_result(tmp_path):
    run_asan(
        tmp_path,
        """record Box:
    number: complex
    text: string
record Wrapper:
    number: complex
    inner: Box
effect Choice:
    fn pick() -> Wrapper:
        ...
fn choose() -> int32 & {Choice}:
    let values: list[int32] = [1, 2]
    let selected = match values:
        [head, ...tail] => perform Choice.pick()
        _ => Wrapper { number: complex(0.0, 0.0), inner: Box { number: complex(0.0, 0.0), text: 'empty' } }
    print(selected.number)
    print(selected.inner.text)
    return 7
fn main() -> None:
    let text: string = `text {1}`
    let inner = Box { number: complex(3.0, 4.0), text: text }
    let result: int32 = handle choose():
        effect Choice.pick():
            let first = resume Wrapper { number: complex(1.0, 2.0), inner: inner }
            let second = resume Wrapper { number: complex(5.0, 6.0), inner: inner }
            return first + second
    print(result)
""",
        "1+2i\ntext 1\n5+6i\ntext 1\n14\n",
    )


def test_match_rest_nested_optional_record_effect_result(tmp_path):
    run_asan(
        tmp_path,
        """record Box:
    number: complex
    text: string
record Wrapper:
    number: complex
    inner: Option[Box]
effect Choice:
    fn pick() -> Wrapper:
        ...
fn choose() -> int32 & {Choice}:
    let values: list[int32] = [1, 2]
    let selected = match values:
        [head, ...tail] => perform Choice.pick()
        _ => Wrapper { number: complex(0.0, 0.0), inner: None }
    print(selected.number)
    return 7
fn main() -> None:
    let text: string = `text {1}`
    let inner = Box { number: complex(3.0, 4.0), text: text }
    let result: int32 = handle choose():
        effect Choice.pick():
            let first = resume Wrapper { number: complex(1.0, 2.0), inner: inner }
            let second = resume Wrapper { number: complex(5.0, 6.0), inner: None }
            return first + second
    print(result)
""",
        "1+2i\n5+6i\n14\n",
    )


def test_match_rest_nested_optional_tuple_effect_result(tmp_path):
    run_asan(
        tmp_path,
        """record Wrapper:
    number: complex
    inner: Option[tuple[complex, string]]
effect Choice:
    fn pick() -> Wrapper:
        ...
fn choose() -> int32 & {Choice}:
    let values: list[int32] = [1, 2]
    let selected = match values:
        [head, ...tail] => perform Choice.pick()
        _ => Wrapper { number: complex(0.0, 0.0), inner: None }
    print(selected.number)
    return 7
fn main() -> None:
    let text: string = `text {1}`
    let inner: tuple[complex, string] = (complex(3.0, 4.0), text)
    let result: int32 = handle choose():
        effect Choice.pick():
            let first = resume Wrapper { number: complex(1.0, 2.0), inner: inner }
            let second = resume Wrapper { number: complex(5.0, 6.0), inner: None }
            return first + second
    print(result)
""",
        "1+2i\n5+6i\n14\n",
    )


def test_match_rest_nested_optional_result_effect_result(tmp_path):
    run_asan(
        tmp_path,
        """record Wrapper:
    number: complex
    inner: Option[Result[complex, string]]
effect Choice:
    fn pick() -> Wrapper:
        ...
fn choose() -> int32 & {Choice}:
    let values: list[int32] = [1, 2]
    let selected = match values:
        [head, ...tail] => perform Choice.pick()
        _ => Wrapper { number: complex(0.0, 0.0), inner: None }
    print(selected.number)
    return 7
fn main() -> None:
    let inner: Result[complex, string] = Err(`error {1}`)
    let result: int32 = handle choose():
        effect Choice.pick():
            let first = resume Wrapper { number: complex(1.0, 2.0), inner: inner }
            let second = resume Wrapper { number: complex(5.0, 6.0), inner: None }
            return first + second
    print(result)
""",
        "1+2i\n5+6i\n14\n",
    )


def test_match_rest_result_optional_string_and_complex(tmp_path):
    run_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> Result[Option[string], complex]:
        ...
fn choose() -> int32 & {Choice}:
    let values: list[int32] = [1, 2]
    let fallback: Result[Option[string], complex] = Ok(None)
    let selected = match values:
        [head, ...tail] => perform Choice.pick()
        _ => fallback
    match selected:
        Ok(text) => print(text ?? 'empty')
        Err(number) => print(number)
        _ => print('unexpected')
    return 7
fn main() -> None:
    let present: Result[Option[string], complex] = Ok(`text {1}`)
    let empty: Result[Option[string], complex] = Ok(None)
    let error: Result[Option[string], complex] = Err(complex(3.0, 4.0))
    let result: int32 = handle choose():
        effect Choice.pick():
            let first = resume present
            let second = resume error
            let third = resume empty
            return first + second + third
    print(result)
""",
        "text 1\n3+4i\nempty\n21\n",
    )


def test_result_pattern_skips_inactive_variadic_payload(tmp_path):
    run_asan(
        tmp_path,
        """fn main() -> None:
    let value: Result[tuple[int32, ...], string] = Err('absent')
    match value:
        Ok((head, ...tail)) => print(head)
        _ => print(0)
""",
        "0\n",
    )


def test_match_keeps_borrowed_subject_alive_after_guard_reassigns_it(tmp_path):
    run_asan(
        tmp_path,
        """let values = [`old {1}`]
fn change() -> bool:
    values := [`new {2}`]
    return false
fn main() -> None:
    match values:
        [first, ...tail] if change() => print('unexpected')
        [first, ...tail] => print(first)
        _ => print('empty')
    print(values)
""",
        "old 1\n[new 2]\n",
    )


def test_rest_only_list_pattern_is_final_irrefutable_arm(tmp_path):
    run_asan(
        tmp_path,
        """fn main() -> None:
    match [1, 2]:
        [...tail] => print(tail)
""",
        "[1, 2]\n",
    )


pytestmark = [
    pytest.mark.e2e,
    E2E_SKIP,
    pytest.mark.skipif(
        sys.platform != "linux" or shutil.which("opt") is None, reason="Linux and LLVM opt required for ASan"
    ),
]


def test_tuple_match_rest_keeps_managed_values_alive(tmp_path):
    run_asan(
        tmp_path,
        """fn main() -> None:
    let value = (1, `two {2}`, `three {3}`)
    match value:
        (1, ...tail) => print(show(tail))
        _ => print(0)
    let (_, second, third) = value
    print(second)
    print(third)
fn show(tail: tuple[string, string]) -> int32:
    let (second, third) = tail
    print(second)
    print(third)
    return 42
""",
        "two 2\nthree 3\n42\ntwo 2\nthree 3\n",
    )


def test_tuple_match_rest_in_or_and_nested_list(tmp_path):
    run_asan(
        tmp_path,
        """fn show(tail: tuple[string]) -> int32:
    let (item,) = tail
    print(item)
    return 42
fn main() -> None:
    let values = [(2, `hello {3}`)]
    match values:
        [(1, ...tail)] or [(2, ...tail)] => print(show(tail))
        _ => print(0)
""",
        "hello 3\n42\n",
    )


def test_variadic_tuple_match_rest_preserves_optional_tail(tmp_path):
    run_asan(
        tmp_path,
        """fn show(head: string, empty: bool) -> int32:
    print(head)
    print(empty)
    return 1
fn inspect(values: tuple[string, ...]) -> None:
    let empty: Option[tuple[string, ...]] = None
    match values:
        (head, ...tail) if head == head => print(show(head, tail == empty))
        _ => print(0)
    return None
fn main() -> None:
    inspect((`first {1}`,))
    inspect((`second {2}`, `third {3}`))
""",
        "first 1\ntrue\n1\nsecond 2\nfalse\n1\n",
    )


def test_variadic_tuple_match_or_selects_tail(tmp_path):
    run_asan(
        tmp_path,
        """fn inspect(values: tuple[int32, ...]) -> None:
    let empty: Option[tuple[int32, ...]] = None
    match values:
        (1, ...tail) or (2, ...tail) => print(tail == empty)
        _ => print(false)
    return None
fn main() -> None:
    inspect((2,))
    inspect((1, 3))
""",
        "true\nfalse\n",
    )


def test_tuple_match_discards_head_and_rest(tmp_path):
    run_asan(
        tmp_path,
        """fn main() -> None:
    let value = (1, 2, 3)
    match value:
        (_, ..._) if false => print(0)
        _ => print(1)
""",
        "1\n",
    )


def test_irrefutable_tuple_rest_can_be_final_arm(tmp_path):
    run_asan(
        tmp_path,
        """fn inspect(values: tuple[int32, ...]) -> None:
    match values:
        (head, ...tail) => print(head)
    return None
fn main() -> None:
    inspect((42,))
""",
        "42\n",
    )


def test_match_guard_releases_string_literal(tmp_path):
    run_asan(
        tmp_path,
        """fn main() -> None:
    let values: list[string] = [`hello {1}`]
    match values:
        [head, ...tail] if '' == head => print(0)
        [head, ...tail] if head != '' => print(head)
        _ => print(0)
""",
        "hello 1\n",
    )


def test_list_match_selects_by_length_and_guard(tmp_path):
    run_asan(
        tmp_path,
        """fn classify(values: list[int32]) -> int32:
    return match values:
        [] => 0
        [first] => first
        [first, second, ...tail] if first == 9 => 90
        [first, second, ...tail] => first + second + int32(tail.len())
        _ => -1
fn main() -> None:
    let empty: list[int32] = []
    print(classify(empty))
    print(classify([3]))
    print(classify([1, 2]))
    print(classify([1, 2, 3, 4]))
    print(classify([9, 2, 3]))
""",
        "0\n3\n3\n5\n90\n",
    )


def test_list_rest_has_own_storage_and_managed_elements(tmp_path):
    run_asan(
        tmp_path,
        """fn main() -> None:
    let items: list[string] = [`first {1}`, `second {2}`]
    match items:
        [head, ...tail] => print(head)
        _ => print(0)
    print(items)
""",
        "first 1\n[first 1, second 2]\n",
    )


def test_rest_mutation_does_not_change_source_and_subject_runs_once(tmp_path):
    run_asan(
        tmp_path,
        """fn values() -> list[int32]:
    print(99)
    return [1, 2, 3]
fn extend(values: list[int32]) -> int32:
    values.append(9)
    return int32(values.len())
fn main() -> None:
    let source = values()
    match source:
        [_, ...tail] => print(extend(tail))
        _ => print(0)
    print(source)
""",
        "99\n3\n[1, 2, 3]\n",
    )


def test_list_literal_pattern_checks_length_before_elements(tmp_path):
    run_asan(
        tmp_path,
        """fn main() -> None:
    let values: list[string] = [`one {1}`]
    match values:
        ['one 1', 'two'] => print(2)
        ['one 1'] => print(1)
        _ => print(0)
""",
        "1\n",
    )


def test_or_list_patterns_bind_from_selected_alternative(tmp_path):
    run_asan(
        tmp_path,
        """fn classify(values: list[int32]) -> int32:
    return match values:
        [1, number] or [number, 1] => number
        _ => 0
fn main() -> None:
    print(classify([1, 7]))
    print(classify([8, 1]))
    print(classify([2, 3]))
""",
        "7\n8\n0\n",
    )


def test_or_rest_patterns_select_and_own_the_matching_tail(tmp_path):
    run_asan(
        tmp_path,
        """fn main() -> None:
    let values: list[string] = [`two {2}`, `three {3}`, `tail {4}`]
    match values:
        ['one', ...tail] or ['two 2', 'three 3', ...tail] => print(tail)
        _ => print(0)
    print(values)
""",
        "[tail 4]\n[two 2, three 3, tail 4]\n",
    )


def test_nested_list_patterns_preserve_managed_values(tmp_path):
    run_asan(
        tmp_path,
        """fn main() -> None:
    let values: list[list[string]] = [[`hello {42}`, `next {7}`]]
    match values:
        [[head, ...tail], ...outer] => print(head)
        _ => print(0)
    print(values.len())
""",
        "hello 42\n1\n",
    )


def test_failing_guard_releases_list_bindings(tmp_path):
    run_asan(
        tmp_path,
        """fn fail() -> Result[bool, int32]:
    return Err(9)
fn run() -> Result[int32, int32]:
    let values: list[string] = [`hello {42}`, `next {7}`]
    try:
        match values:
            [head, ...tail] if try fail() => print(head)
            _ => print(0)
    catch Err(error):
        print(values)
    return Ok(0)
fn main() -> None:
    run()
""",
        "[hello 42, next 7]\n",
    )


def test_rest_retains_class_elements(tmp_path):
    run_asan(
        tmp_path,
        """class Box:
    pub number: int32
    fn new(number: int32):
        self.number = number
fn show(values: list[Box]) -> None:
    print(values.get(0).number)
    return None
fn main() -> None:
    let values: list[Box] = [Box(1), Box(2)]
    match values:
        [_, ...tail] => show(tail)
        _ => print(0)
""",
        "2\n",
    )


def test_bool_list_pattern_uses_boolean_element_width(tmp_path):
    run_asan(
        tmp_path,
        """fn main() -> None:
    let values: list[bool] = [true, false]
    match values:
        [true, second] => print(second)
        _ => print(true)
""",
        "false\n",
    )


def test_returned_tail_outlives_temporary_subject(tmp_path):
    run_asan(
        tmp_path,
        """fn suffix(values: list[string]) -> list[string]:
    return match values:
        [_, ...tail] => tail
        _ => ['fallback']
fn main() -> None:
    let tail = suffix([`first {1}`, `second {2}`])
    print(tail)
""",
        "[second 2]\n",
    )


def test_list_pattern_with_nested_class_fields(tmp_path):
    run_asan(
        tmp_path,
        """class Box:
    pub number: int32
    fn new(number: int32):
        self.number = number
fn main() -> None:
    let values: list[Box] = [Box(7)]
    match values:
        [Box { number }] => print(number)
        _ => print(0)
""",
        "7\n",
    )
