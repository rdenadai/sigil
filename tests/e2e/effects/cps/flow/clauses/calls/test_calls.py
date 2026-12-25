"""Effectful calls in clauses propagate to the outer handler."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_with_asan


pytestmark = [pytest.mark.e2e, E2E_SKIP]


@pytest.mark.parametrize("source", ["perform Choice.second()", "read()"])
def test_outer_clause_binding_uses_declared_option_abi(tmp_path: Path, source: str) -> None:
    # docs/examples/04-expert/20-effects.sl: outer operations use the binding's declared ABI.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...

fn read() -> int32 & {Choice}:
    return perform Choice.second()

fn choose() -> int32 & {Choice}:
    return perform Choice.first()

fn show(selected: Option[int32]) -> bool:
    let expected: Option[int32] = 3
    return selected == expected

fn route(callback: Callable[int32] & {Choice}) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            let selected: Option[int32] = SOURCE
            print(show(selected))
            return resume 7

fn main() -> None:
    let result: int32 = handle route(choose):
        effect Choice.first() => resume 0
        effect Choice.second() => resume 3
    print(result)
""".replace("SOURCE", source),
        "true\n7\n",
    )


@pytest.mark.parametrize("source", ["perform Choice.second()", "read()"])
def test_outer_clause_binding_retains_managed_option(tmp_path: Path, source: str) -> None:
    # docs/examples/04-expert/20-effects.sl: converted bindings own managed payloads.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> string:
        ...

fn read() -> string & {Choice}:
    return perform Choice.second()

fn choose() -> int32 & {Choice}:
    return perform Choice.first()

fn show(selected: Option[string], text: string) -> bool:
    let expected: Option[string] = text
    return selected == expected

fn route(callback: Callable[int32] & {Choice}, text: string) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            let selected: Option[string] = SOURCE
            print(show(selected, text))
            return resume 7

fn main() -> None:
    let text: string = input()
    let result: int32 = handle route(choose, text):
        effect Choice.first() => resume 0
        effect Choice.second() => resume text
    print(result)
""".replace("SOURCE", source),
        "true\n7\n",
        input_data="owned\n",
    )


def test_scalar_resume_binding_uses_declared_option_abi(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: completed resumes respect declared bindings.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    return perform Choice.pick() + 1

fn show(selected: Option[int32]) -> bool:
    let expected: Option[int32] = 4
    return selected == expected

fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick():
            let selected: Option[int32] = resume 3
            print(show(selected))
            return 7
    print(result)
""",
        "true\n7\n",
    )


def test_clause_return_none_produces_absent_option(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: None is absence, not an option payload.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> Option[int32] & {Choice}:
    perform Choice.pick()
    return 1

fn main() -> None:
    let absent: Option[int32] = None
    let result: Option[int32] = handle choose():
        effect Choice.pick():
            resume 2
            return None
    print(result == absent)
""",
        "true\n",
    )


def test_clause_return_widens_after_resume(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: clause returns use the handle result ABI.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> int64 & {Choice}:
    perform Choice.pick()
    return 9

fn main() -> None:
    let value: int32 = 42
    let result: int64 = handle choose():
        effect Choice.pick():
            resume 1
            return value
    print(result)
""",
        "42\n",
    )


def test_staged_resume_binding_coerces_managed_option(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: resume bindings use the declared destination ABI.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...

fn choose(text: string) -> string & {Choice}:
    perform Choice.pick()
    return text

fn main() -> None:
    let text: string = input()
    let expected: Option[string] = text
    let result: string = handle choose(text):
        effect Choice.pick():
            let first: Option[string] = resume 3
            print(first == expected)
            return resume 4
    print(result)
""",
        "true\nowned\n",
        input_data="owned\n",
    )


def test_managed_handler_releases_discarded_owned_call(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: discarded values are released.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> string:
        ...

fn make() -> string:
    return `value {1}`

fn choose() -> string & {Choice}:
    return perform Choice.pick()

fn main() -> None:
    let result: string = handle choose():
        effect Choice.pick():
            make()
            return resume 'ok'
    print(result)
""",
        "ok\n",
    )


@pytest.mark.parametrize(
    ("outer", "expected"),
    [
        ("effect Choice.second() => resume 2", "outer\n12\n"),
        (
            "effect Choice.second():\n            let first: int32 = resume 2\n            let second: int32 = resume 3\n            return first + second",
            "outer\nouter\n25\n",
        ),
    ],
)
def test_clause_call_continues_after_outer_resume(tmp_path: Path, outer: str, expected: str) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...

fn pick() -> int32 & {Choice}:
    return perform Choice.second()

fn choose() -> int32 & {Choice}:
    return perform Choice.first() + 10

fn route(callback: Callable[int32] & {Choice}, label: string) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            let picked: int32 = pick()
            print(label)
            return resume picked

fn main() -> None:
    let label: string = 'outer'
    let result: int32 = handle route(choose, label):
        effect Choice.first() => resume 0
        OUTER_CLAUSE
    print(result)
""".replace("OUTER_CLAUSE", outer),
        expected,
    )


def test_clause_call_releases_managed_result_after_resume(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> string:
        ...

fn read() -> string & {Choice}:
    return perform Choice.second()

fn choose() -> int32 & {Choice}:
    return perform Choice.first() + 10

fn route(callback: Callable[int32] & {Choice}, label: string) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            let picked: string = read()
            print(label)
            return resume int32(len(picked))

fn main() -> None:
    let label: string = 'outer'
    let result: int32 = handle route(choose, label):
        effect Choice.first() => resume 0
        effect Choice.second() => resume 'owned'
    print(result)
""",
        "outer\n15\n",
    )


def test_clause_returns_effectful_call_result_from_outer_handler(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> string:
        ...
    fn second() -> string:
        ...

fn read() -> string & {Choice}:
    return perform Choice.second()

fn choose() -> string & {Choice}:
    return perform Choice.first()

fn route(callback: Callable[string] & {Choice}, label: string) -> string & {Choice}:
    return handle callback():
        effect Choice.first():
            print(label)
            return read()

fn main() -> None:
    let label: string = 'outer'
    let result: string = handle route(choose, label):
        effect Choice.first() => resume 'fallback'
        effect Choice.second() => resume 'owned'
    print(result)
""",
        "outer\nowned\n",
    )


def test_clause_discards_effectful_call_result_before_resuming(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> None:
        ...

fn signal() -> None & {Choice}:
    perform Choice.second()

fn choose() -> int32 & {Choice}:
    return perform Choice.first() + 10

fn route(callback: Callable[int32] & {Choice}, label: string) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            signal()
            print(label)
            return resume 1

fn main() -> None:
    let label: string = 'outer'
    let result: int32 = handle route(choose, label):
        effect Choice.first() => resume 0
        effect Choice.second() => resume None
    print(result)
""",
        "outer\n11\n",
    )


def test_clause_releases_discarded_managed_call_result(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> string:
        ...

fn read() -> string & {Choice}:
    return perform Choice.second()

fn choose() -> int32 & {Choice}:
    return perform Choice.first() + 10

fn route(callback: Callable[int32] & {Choice}) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            let _ = read()
            return resume 1

fn main() -> None:
    let result: int32 = handle route(choose):
        effect Choice.first() => resume 0
        effect Choice.second() => resume 'owned'
    print(result)
""",
        "11\n",
    )


def test_clause_releases_discarded_tuple_call_result(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: discarded tuples release managed members on each resume.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> tuple[string, string]:
        ...

fn read() -> tuple[string, string] & {Choice}:
    return perform Choice.second()

fn choose() -> int32 & {Choice}:
    return perform Choice.first() + 10

fn route(callback: Callable[int32] & {Choice}) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            let _ = read()
            return resume 1

fn main() -> None:
    let label: string = input()
    let result: int32 = handle route(choose):
        effect Choice.first() => resume 0
        effect Choice.second():
            let first: int32 = resume (label, label)
            let second: int32 = resume (label, label)
            return first + second
    print(result)
""",
        "22\n",
        input_data="owned\n",
    )


@pytest.mark.parametrize("answer", ["Ok((label, label))", "Err(label)"])
def test_clause_releases_discarded_result_with_tuple(tmp_path: Path, answer: str) -> None:
    # docs/examples/04-expert/20-effects.sl: discarded Result variants release managed values.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> Result[tuple[string, string], string]:
        ...

fn read() -> Result[tuple[string, string], string] & {Choice}:
    return perform Choice.second()

fn choose() -> int32 & {Choice}:
    return perform Choice.first() + 10

fn route(callback: Callable[int32] & {Choice}) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            let _ = read()
            return resume 1

fn main() -> None:
    let label: string = input()
    let result: int32 = handle route(choose):
        effect Choice.first() => resume 0
        effect Choice.second():
            let first: int32 = resume ANSWER
            let second: int32 = resume ANSWER
            return first + second
    print(result)
""".replace("ANSWER", answer),
        "22\n",
        input_data="owned\n",
    )


def test_generic_clause_retains_optional_local_across_outer_resume(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: specialized optional locals retain their payloads.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...

fn choose() -> Option[string] & {Choice}:
    perform Choice.first()
    return 'unused'

fn route[T](value: T, callback: Callable[T] & {Choice}) -> T & {Choice}:
    return handle callback():
        effect Choice.first():
            let saved: T = value
            perform Choice.second()
            return saved

fn main() -> None:
    let label: Option[string] = input()
    let result: Option[string] = handle route[Option[string]](label, choose):
        effect Choice.first() => resume 0
        effect Choice.second():
            let first: Option[string] = resume 1
            let second: Option[string] = resume 2
            return first
    print(result == label)
""",
        "true\n",
        input_data="owned\n",
    )


def test_generic_clause_retains_result_tuple_local_across_outer_resume(tmp_path: Path) -> None:
    # docs/examples/04-expert/20-effects.sl: specialized Result payloads survive multi-shot frames.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...

fn choose() -> Result[tuple[string, string], string] & {Choice}:
    perform Choice.first()
    return Ok(('unused', 'unused'))

fn route[T](value: T, callback: Callable[T] & {Choice}) -> T & {Choice}:
    return handle callback():
        effect Choice.first():
            let saved: T = value
            perform Choice.second()
            return saved

fn main() -> None:
    let text: string = input()
    let label: Result[tuple[string, string], string] = Ok((text, text))
    let result: Result[tuple[string, string], string] = handle route[Result[tuple[string, string], string]](label, choose):
        effect Choice.first() => resume 0
        effect Choice.second():
            let first: Result[tuple[string, string], string] = resume 1
            let second: Result[tuple[string, string], string] = resume 2
            return first
    print(result == label)
    print(text)
""",
        "true\nowned\n",
        input_data="owned\n",
    )


@pytest.mark.parametrize("text_first", [False, True])
def test_generic_clause_keeps_distinct_specialized_locals(tmp_path: Path, text_first: bool) -> None:
    # docs/examples/04-expert/20-effects.sl: clause specializations must not share value ABIs.
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...

fn choose_number() -> int32 & {Choice}:
    perform Choice.first()
    return 0

fn choose_text() -> string & {Choice}:
    perform Choice.first()
    return 'unused'

fn route[T](value: T, callback: Callable[T] & {Choice}) -> T & {Choice}:
    return handle callback():
        effect Choice.first():
            let saved: T = value
            perform Choice.second()
            return saved

fn main() -> None:
    let label: string = input()
    SPECIALIZED_CALLS
    print(number)
    print(text)
    print(label)
""".replace(
            "    SPECIALIZED_CALLS",
            "\n".join(
                [
                    "    let text: string = handle route[string](label, choose_text):\n"
                    "        effect Choice.first() => resume 0\n"
                    "        effect Choice.second() => resume 1",
                    "    let number: int32 = handle route[int32](42, choose_number):\n"
                    "        effect Choice.first() => resume 0\n"
                    "        effect Choice.second() => resume 1",
                ][:: 1 if text_first else -1]
            ),
        ),
        "42\nowned\nowned\n",
        input_data="owned\n",
    )


def test_clause_releases_discarded_optional_call_result(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> Option[string]:
        ...

fn read() -> Option[string] & {Choice}:
    return perform Choice.second()

fn choose() -> int32 & {Choice}:
    return perform Choice.first() + 10

fn route(callback: Callable[int32] & {Choice}) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            let _ = read()
            return resume 1

fn main() -> None:
    let label: Option[string] = input()
    let result: int32 = handle route(choose):
        effect Choice.first() => resume 0
        effect Choice.second():
            let first: int32 = resume label
            let second: int32 = resume label
            return first + second
    print(result)
""",
        "22\n",
        input_data="owned\n",
    )


@pytest.mark.parametrize(
    ("return_type", "expression"),
    [("string", "`value:{label}`"), ("Option[string]", "label"), ("Result[int32, string]", "Err(label)")],
)
def test_clause_releases_pure_call_result_after_outer_perform(
    tmp_path: Path, return_type: str, expression: str
) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...

fn decorate(label: string) -> RETURN_TYPE:
    return EXPRESSION

fn choose() -> int32 & {Choice}:
    return perform Choice.first() + 10

fn route(callback: Callable[int32] & {Choice}, label: string) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            let selected: int32 = perform Choice.second()
            let _ = decorate(label)
            return resume selected

fn main() -> None:
    let label: string = input()
    let result: int32 = handle route(choose, label):
        effect Choice.first() => resume 0
        effect Choice.second() => resume 1
    print(result)
""".replace("RETURN_TYPE", return_type).replace("EXPRESSION", expression),
        "11\n",
        input_data="owned\n",
    )


def test_clause_normalizes_nested_effectful_call_argument(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...

fn pick() -> int32 & {Choice}:
    return perform Choice.second()

fn add(value: int32) -> int32:
    return value + 1

fn choose() -> int32 & {Choice}:
    return perform Choice.first() + 10

fn route(callback: Callable[int32] & {Choice}) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            let picked: int32 = add(pick())
            return resume picked

fn main() -> None:
    let result: int32 = handle route(choose):
        effect Choice.first() => resume 0
        effect Choice.second() => resume 2
    print(result)
""",
        "13\n",
    )


def test_clause_continues_after_two_effectful_calls(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...
    fn third() -> int32:
        ...

fn pick() -> int32 & {Choice}:
    return perform Choice.second()

fn next() -> int32 & {Choice}:
    return perform Choice.third()

fn choose() -> int32 & {Choice}:
    return perform Choice.first() + 10

fn route(callback: Callable[int32] & {Choice}) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            let first: int32 = pick()
            let second: int32 = next()
            return resume first + second

fn main() -> None:
    let result: int32 = handle route(choose):
        effect Choice.first() => resume 0
        effect Choice.second() => resume 2
        effect Choice.third() => resume 3
    print(result)
""",
        "15\n",
    )


def test_clause_class_field_assignment_waits_for_outer_call(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...

class Box:
    value: int32 = 0

fn pick() -> int32 & {Choice}:
    return perform Choice.second()

fn choose() -> int32 & {Choice}:
    return perform Choice.first() + 10

fn route(callback: Callable[int32] & {Choice}, box: Box) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            box.value := pick()
            return resume box.value

fn main() -> None:
    let box: Box = Box()
    let result: int32 = handle route(choose, box):
        effect Choice.first() => resume 0
        effect Choice.second() => resume 2
    print(result)
    print(box.value)
""",
        "12\n2\n",
    )


def test_clause_managed_class_field_assignment_releases_old_value(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> string:
        ...

class Box:
    value: string = 'before'

fn read() -> string & {Choice}:
    return perform Choice.second()

fn choose() -> int32 & {Choice}:
    return perform Choice.first() + 10

fn route(callback: Callable[int32] & {Choice}, box: Box) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            box.value := read()
            return resume int32(len(box.value))

fn main() -> None:
    let box: Box = Box()
    let result: int32 = handle route(choose, box):
        effect Choice.first() => resume 0
        effect Choice.second() => resume 'owned'
    print(result)
    print(box.value)
""",
        "15\nowned\n",
    )


def test_clause_effectful_method_call_resumes_through_outer_handler(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...

class Reader:
    fn pick() -> int32 & {Choice}:
        return perform Choice.second()

fn choose() -> int32 & {Choice}:
    return perform Choice.first() + 10

fn route(callback: Callable[int32] & {Choice}, reader: Reader) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            let picked: int32 = reader.pick()
            return resume picked

fn main() -> None:
    let reader: Reader = Reader()
    let result: int32 = handle route(choose, reader):
        effect Choice.first() => resume 0
        effect Choice.second() => resume 2
    print(result)
""",
        "12\n",
    )


def test_clause_captured_callable_resumes_through_outer_handler(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...

fn pick() -> int32 & {Choice}:
    return perform Choice.second()

fn choose() -> int32 & {Choice}:
    return perform Choice.first() + 10

fn route(callback: Callable[int32] & {Choice}, operation: Callable[int32] & {Choice}) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            let picked: int32 = operation()
            return resume picked

fn main() -> None:
    let result: int32 = handle route(choose, pick):
        effect Choice.first() => resume 0
        effect Choice.second() => resume 2
    print(result)
""",
        "12\n",
    )


@pytest.mark.parametrize("value", ["pick()", "perform Choice.second()"])
def test_clause_assignment_waits_for_effectful_call(tmp_path: Path, value: str) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...

fn pick() -> int32 & {Choice}:
    return perform Choice.second()

fn choose() -> int32 & {Choice}:
    return perform Choice.first() + 10

fn route(callback: Callable[int32] & {Choice}) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            let selected: int32 = 0
            selected := VALUE
            return resume selected

fn main() -> None:
    let result: int32 = handle route(choose):
        effect Choice.first() => resume 0
        effect Choice.second() => resume 2
    print(result)
""".replace("VALUE", value),
        "12\n",
    )


def test_clause_managed_assignment_releases_replaced_value_after_call(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn second() -> string:
        ...

fn read() -> string & {Choice}:
    return perform Choice.second()

fn choose() -> int32 & {Choice}:
    return perform Choice.first() + 10

fn route(callback: Callable[int32] & {Choice}) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            let label: string = 'before'
            label := read()
            print(label)
            return resume int32(len(label))

fn main() -> None:
    let result: int32 = handle route(choose):
        effect Choice.first() => resume 0
        effect Choice.second() => resume 'owned'
    print(result)
""",
        "owned\n15\n",
    )
