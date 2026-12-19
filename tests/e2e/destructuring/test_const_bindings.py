"""Const binding coverage for docs/examples/02-intermediate/18-destructuring.sl."""

import shutil
import sys

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_asan, run_with_asan

pytestmark = [
    pytest.mark.e2e,
    E2E_SKIP,
    pytest.mark.skipif(
        sys.platform != "linux" or shutil.which("opt") is None, reason="Linux and LLVM opt required for ASan"
    ),
]


@pytest.mark.parametrize("multi", [False, True])
def test_handler_for_const_destructuring_restores_shadow(tmp_path, multi):
    handler = "let a = resume true\n            let b = resume false\n            return a + b"
    expected = "hello\nhello\nouter\nhello\nouter\nhello\nhello\nouter\nhello\nouter\n4\n"
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn guard() -> bool:
        ...
    fn next() -> int32:
        ...
fn choose() -> int32 & {Choice}:
    return perform Choice.first()
fn noop() -> None:
    return None
fn route(callback: Callable[int32] & {Choice}, text: string) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            let label: string = 'outer'
            for value in 1..3:
                match value:
                    number if perform Choice.guard() => noop()
                    _ => noop()
                const (label, count) = (text, value)
                perform Choice.next()
                print(label)
            print(label)
            return resume 1
fn main() -> None:
    let text: string = input()
    let result: int32 = handle route(choose, text):
        effect Choice.first() => resume 0
        effect Choice.guard():
            HANDLER
        effect Choice.next() => resume 0
    print(result)
""".replace("HANDLER", handler if multi else "return resume true"),
        expected if multi else "hello\nhello\nouter\n1\n",
        input_data="hello\n",
    )


@pytest.mark.parametrize(("kind", "literal"), [("set[int32]", "{1, 2}"), ("map[string, int32]", "{'a': 1, 'b': 2}")])
@pytest.mark.parametrize(
    ("handler", "expected"),
    [
        ("return resume 0", "2\n1\n"),
        ("let a = resume 0\n            let b = resume 0\n            return a + b", "2\n2\n2\n"),
        ("abort 9", "9\n"),
    ],
)
def test_handler_const_collection_after_guard(tmp_path, kind, literal, handler, expected):
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn guard() -> bool:
        ...
    fn next() -> int32:
        ...
fn choose() -> int32 & {Choice}:
    return perform Choice.first()
fn noop() -> None:
    return None
fn route(callback: Callable[int32] & {Choice}, items: KIND) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            for value in 1..2:
                match value:
                    number if perform Choice.guard() => noop()
                    _ => noop()
                const (copy, count) = (items, value)
                perform Choice.next()
                print(len(copy))
            return resume 1
fn main() -> None:
    let items: KIND = LITERAL
    let result: int32 = handle route(choose, items):
        effect Choice.first() => resume 0
        effect Choice.guard() => resume true
        effect Choice.next():
            HANDLER
    print(result)
""".replace("KIND", kind)
        .replace("LITERAL", literal)
        .replace("HANDLER", handler),
        expected,
    )


@pytest.mark.parametrize(
    ("handler", "expected"),
    [
        ("return resume 0", "hello\n2\n1\n"),
        ("let a = resume 0\n            let b = resume 0\n            return a + b", "hello\n2\nhello\n2\n2\n"),
        ("abort 9", "9\n"),
    ],
)
def test_handler_nested_const_destructuring_after_guard(tmp_path, handler, expected):
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn guard() -> bool:
        ...
    fn next() -> int32:
        ...
fn choose() -> int32 & {Choice}:
    return perform Choice.first()
fn noop() -> None:
    return None
fn route(callback: Callable[int32] & {Choice}, text: string) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            for value in 1..2:
                match value:
                    number if perform Choice.guard() => noop()
                    _ => noop()
                const ((label, count), end) = ((text, value), value + 1)
                perform Choice.next()
                print(label)
                print(end)
            return resume 1
fn main() -> None:
    let text: string = input()
    let result: int32 = handle route(choose, text):
        effect Choice.first() => resume 0
        effect Choice.guard() => resume true
        effect Choice.next():
            HANDLER
    print(result)
""".replace("HANDLER", handler),
        expected,
        input_data="hello\n",
    )


@pytest.mark.parametrize("tail", ["value", "complex(1.0, 2.0)"])
@pytest.mark.parametrize(
    ("handler", "expected"),
    [
        ("return resume 0", "hello\nworld\n1\n"),
        ("let a = resume 0\n            let b = resume 0\n            return a + b", "hello\nworld\nhello\nworld\n2\n"),
        ("abort 9", "9\n"),
    ],
)
def test_handler_const_tuple_rest_after_guard(tmp_path, handler, expected, tail):
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn guard() -> bool:
        ...
    fn next() -> int32:
        ...
fn choose() -> int32 & {Choice}:
    return perform Choice.first()
fn noop() -> None:
    return None
fn route(callback: Callable[int32] & {Choice}, a: string, b: string) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            for value in 1..2:
                match value:
                    number if perform Choice.guard() => noop()
                    _ => noop()
                const (head, ...tail) = (a, b, TAIL)
                perform Choice.next()
                const (word, count) = tail
                print(head)
                print(word)
            return resume 1
fn main() -> None:
    let a: string = input()
    let b: string = input()
    let result: int32 = handle route(choose, a, b):
        effect Choice.first() => resume 0
        effect Choice.guard() => resume true
        effect Choice.next():
            HANDLER
    print(result)
""".replace("HANDLER", handler).replace("TAIL", tail),
        expected,
        input_data="hello\nworld\n",
    )


@pytest.mark.parametrize(
    ("handler", "expected"),
    [
        ("return resume 0", "1+2i\n1\n"),
        ("let a = resume 0\n            let b = resume 0\n            return a + b", "1+2i\n1+2i\n2\n"),
        ("abort 9", "9\n"),
    ],
)
def test_handler_const_complex_after_guard(tmp_path, handler, expected):
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn guard() -> bool:
        ...
    fn next() -> int32:
        ...
fn choose() -> int32 & {Choice}:
    return perform Choice.first()
fn noop() -> None:
    return None
fn route(callback: Callable[int32] & {Choice}) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            for value in 1..2:
                match value:
                    number if perform Choice.guard() => noop()
                    _ => noop()
                const (number, count) = (complex(1.0, 2.0), value)
                perform Choice.next()
                print(number)
            return resume 1
fn main() -> None:
    let result: int32 = handle route(choose):
        effect Choice.first() => resume 0
        effect Choice.guard() => resume true
        effect Choice.next():
            HANDLER
    print(result)
""".replace("HANDLER", handler),
        expected,
    )


@pytest.mark.parametrize(
    ("handler", "expected"),
    [
        ("return resume pair", "hello\n3\n1\n"),
        ("let a = resume pair\n            let b = resume pair\n            return a + b", "hello\n3\nhello\n3\n2\n"),
        ("abort 9", "9\n"),
    ],
)
@pytest.mark.parametrize(
    ("pattern", "count"), [("Pair { label, count }", "count"), ("Pair { label, ...rest: Rest }", "rest.count")]
)
def test_handler_record_const_initializer_suspends_after_guard(tmp_path, handler, expected, pattern, count):
    run_with_asan(
        tmp_path,
        """record Pair:
    label: string
    count: int32
record Rest:
    count: int32
effect Choice:
    fn first() -> int32:
        ...
    fn guard() -> bool:
        ...
    fn pair() -> Pair:
        ...
fn choose() -> int32 & {Choice}:
    return perform Choice.first()
fn noop() -> None:
    return None
fn route(callback: Callable[int32] & {Choice}) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            for value in 1..2:
                match value:
                    number if perform Choice.guard() => noop()
                    _ => noop()
                const PATTERN = perform Choice.pair()
                print(label)
                print(COUNT)
            return resume 1
fn main() -> None:
    let text: string = input()
    let pair: Pair = Pair { label: text, count: 3 }
    let result: int32 = handle route(choose):
        effect Choice.first() => resume 0
        effect Choice.guard() => resume true
        effect Choice.pair():
            HANDLER
    print(result)
""".replace("HANDLER", handler)
        .replace("PATTERN", pattern)
        .replace("COUNT", count),
        expected,
        input_data="hello\n",
    )


@pytest.mark.parametrize(
    ("handler", "expected"),
    [
        ("return resume Box(`hello {1}`)", "hello 1\n1\n"),
        (
            "let a = resume Box(`hello {1}`)\n            let b = resume Box(`world {2}`)\n            return a + b",
            "hello 1\nworld 2\n2\n",
        ),
        ("abort 9", "9\n"),
    ],
)
@pytest.mark.parametrize("generic", [False, True])
def test_handler_class_const_initializer_suspends_after_guard(tmp_path, handler, expected, generic):
    run_with_asan(
        tmp_path,
        """class Box:
    pub value: string
    fn new(value: string):
        self.value = value
effect Choice:
    fn first() -> int32:
        ...
    fn guard() -> bool:
        ...
    fn box() -> Box:
        ...
fn choose() -> int32 & {Choice}:
    return perform Choice.first()
fn noop() -> None:
    return None
fn route(callback: Callable[int32] & {Choice}) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            for item in 1..2:
                match item:
                    number if perform Choice.guard() => noop()
                    _ => noop()
                const Box { value } = perform Choice.box()
                print(value)
            return resume 1
fn main() -> None:
    let result: int32 = handle route(choose):
        effect Choice.first() => resume 0
        effect Choice.guard() => resume true
        effect Choice.box():
            HANDLER
    print(result)
""".replace("HANDLER", handler)
        .replace("class Box:", "class Box[T]:" if generic else "class Box:")
        .replace("pub value: string", "pub value: T" if generic else "pub value: string")
        .replace("fn new(value: string)", "fn new(value: T)" if generic else "fn new(value: string)")
        .replace("-> Box:", "-> Box[string]:" if generic else "-> Box:")
        .replace("resume Box(", "resume Box[string](" if generic else "resume Box("),
        expected,
    )


@pytest.mark.parametrize(
    ("kind", "values", "head"), [("int32", "(3, 4)", "3"), ("string", "(`a {1}`, `b {2}`)", "a 1")]
)
@pytest.mark.parametrize(
    ("handler", "repeats"),
    [
        ("return resume 0", 1),
        ("let a = resume 0\n            let b = resume 0\n            return a + b", 2),
        ("abort 9", 0),
    ],
)
def test_handler_variadic_tuple_rest_after_suspending_guard(tmp_path, kind, values, head, handler, repeats):
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn guard() -> bool:
        ...
    fn next() -> int32:
        ...
fn choose() -> int32 & {Choice}:
    return perform Choice.first()
fn noop() -> None:
    return None
fn route(callback: Callable[int32] & {Choice}, values: tuple[KIND, ...]) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            for item in 1..2:
                match item:
                    number if perform Choice.guard() => noop()
                    _ => noop()
                const (head, ...tail) = values
                let empty: Option[tuple[KIND, ...]] = None
                perform Choice.next()
                print(head)
                print(tail == empty)
            return resume 1
fn main() -> None:
    let result: int32 = handle route(choose, VALUES):
        effect Choice.first() => resume 0
        effect Choice.guard() => resume true
        effect Choice.next():
            HANDLER
    print(result)
""".replace("KIND", kind)
        .replace("VALUES", values)
        .replace("HANDLER", handler),
        (f"{head}\nfalse\n" * repeats) + (f"{repeats}\n" if repeats else "9\n"),
    )


@pytest.mark.parametrize(
    ("handler", "expected"),
    [
        ("return resume 0", "hello\n1\n"),
        ("let a = resume 0\n            let b = resume 0\n            return a + b", "hello\nhello\n2\n"),
        ("abort 9", "9\n"),
    ],
)
def test_handler_tuple_with_record_after_suspending_guard(tmp_path, handler, expected):
    run_with_asan(
        tmp_path,
        """record Box:
    text: string
effect Choice:
    fn first() -> int32:
        ...
    fn guard() -> bool:
        ...
    fn next() -> int32:
        ...
fn choose() -> int32 & {Choice}:
    return perform Choice.first()
fn noop() -> None:
    return None
fn route(callback: Callable[int32] & {Choice}, box: Box) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            for item in 1..2:
                match item:
                    number if perform Choice.guard() => noop()
                    _ => noop()
                const (copy, count) = (box, item)
                perform Choice.next()
                print(copy.text)
            return resume 1
fn main() -> None:
    let box: Box = Box { text: input() }
    let result: int32 = handle route(choose, box):
        effect Choice.first() => resume 0
        effect Choice.guard() => resume true
        effect Choice.next():
            HANDLER
    print(result)
""".replace("HANDLER", handler),
        expected,
        input_data="hello\n",
    )


@pytest.mark.parametrize(
    ("handler", "expected"),
    [
        ("return resume 0", "hello\n1\n"),
        ("let a = resume 0\n            let b = resume 0\n            return a + b", "hello\nhello\n2\n"),
        ("abort 9", "9\n"),
    ],
)
def test_handler_tuple_with_option_after_suspending_guard(tmp_path, handler, expected):
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn first() -> int32:
        ...
    fn guard() -> bool:
        ...
    fn next() -> int32:
        ...
fn choose() -> int32 & {Choice}:
    return perform Choice.first()
fn noop() -> None:
    return None
fn route(callback: Callable[int32] & {Choice}, text: Option[string]) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            for item in 1..2:
                match item:
                    number if perform Choice.guard() => noop()
                    _ => noop()
                const (copy, count) = (text, item)
                perform Choice.next()
                print(copy ?? 'empty')
            return resume 1
fn main() -> None:
    let text: Option[string] = input()
    let result: int32 = handle route(choose, text):
        effect Choice.first() => resume 0
        effect Choice.guard() => resume true
        effect Choice.next():
            HANDLER
    print(result)
""".replace("HANDLER", handler),
        expected,
        input_data="hello\n",
    )


@pytest.mark.parametrize(
    ("handler", "expected"),
    [
        ("return resume 0", "hello\n1\n"),
        ("let a = resume 0\n            let b = resume 0\n            return a + b", "hello\nhello\n2\n"),
        ("abort 9", "9\n"),
    ],
)
def test_handler_tuple_with_class_after_suspending_guard(tmp_path, handler, expected):
    run_with_asan(
        tmp_path,
        """class Box:
    pub text: string
    fn new(text: string):
        self.text = text
effect Choice:
    fn first() -> int32:
        ...
    fn guard() -> bool:
        ...
    fn next() -> int32:
        ...
fn choose() -> int32 & {Choice}:
    return perform Choice.first()
fn noop() -> None:
    return None
fn route(callback: Callable[int32] & {Choice}, box: Box) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            for item in 1..2:
                match item:
                    number if perform Choice.guard() => noop()
                    _ => noop()
                const (copy, count) = (box, item)
                perform Choice.next()
                print(copy.text)
            return resume 1
fn main() -> None:
    let box: Box = Box(input())
    let result: int32 = handle route(choose, box):
        effect Choice.first() => resume 0
        effect Choice.guard() => resume true
        effect Choice.next():
            HANDLER
    print(result)
""".replace("HANDLER", handler),
        expected,
        input_data="hello\n",
    )


def test_const_initializer_once_and_reexport(tmp_path):
    (tmp_path / "state.sl").write_text("""fn values() -> tuple[string, int32, int32]:
    print('once')
    return (`hello {42}`, 2, 3)
export const (text, ...rest) = values()
""")
    (tmp_path / "facade.sl").write_text("from state import text, rest\nexport text, rest\n")
    run_asan(
        tmp_path,
        """from facade import text, rest
fn main() -> None:
    const (left, right, ...empty) = rest
    const () = empty
    print(text)
    print(left)
    print(right)
""",
        "once\nhello 42\n2\n3\n",
    )


@pytest.mark.parametrize("abort", [False, True])
def test_const_rest_effect_result(tmp_path, abort):
    handler = (
        "abort 0"
        if abort
        else "let first = resume (`one {1}`, 2, 3)\n"
        "            let second = resume (`two {2}`, 4, 5)\n"
        "            return first + second"
    )
    run_asan(
        tmp_path,
        f"""effect Choice:
    fn pick() -> tuple[string, int32, int32]:
        ...
fn choose() -> int32 & {{Choice}}:
    const (text, ...rest) = perform Choice.pick()
    const (left, right) = rest
    print(text)
    return left + right
fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick():
            {handler}
    print(result)
""",
        "0\n" if abort else "one 1\ntwo 2\n14\n",
    )


def test_const_rest_survives_later_effect(tmp_path):
    run_asan(
        tmp_path,
        """effect Choice:
    fn pick() -> int32:
        ...
fn choose() -> int32 & {Choice}:
    const (text, ...rest) = (`value {1}`, `remaining {2}`, 4)
    let chosen = perform Choice.pick()
    const (other, count) = rest
    print(text)
    print(other)
    return chosen + count
fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick():
            let first = resume 1
            let second = resume 2
            return first + second
    print(result)
""",
        "value 1\nremaining 2\nvalue 1\nremaining 2\n11\n",
    )


@pytest.mark.parametrize("abort", [False, True])
def test_const_record_rest_effect_result(tmp_path, abort):
    handler = (
        "abort 0"
        if abort
        else "let first = resume Config { text: `one {1}`, value: complex(1.0, 2.0), count: 2 }\n"
        "            let second = resume Config { text: `two {2}`, value: complex(3.0, 4.0), count: 3 }\n"
        "            return first + second"
    )
    run_asan(
        tmp_path,
        f"""record Config:
    text: string
    value: complex
    count: int32
record Rest:
    value: complex
    count: int32
effect Choice:
    fn pick() -> Config:
        ...
fn choose() -> int32 & {{Choice}}:
    const Config {{ text, ...rest: Rest }} = perform Choice.pick()
    print(text)
    print(rest.value)
    return rest.count
fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick():
            {handler}
    print(result)
""",
        "0\n" if abort else "one 1\n1+2i\ntwo 2\n3+4i\n5\n",
    )


@pytest.mark.parametrize("abort", [False, True])
def test_class_destructured_field_survives_effect(tmp_path, abort):
    handler = (
        "abort 0"
        if abort
        else "let first = resume 1\n            let second = resume 2\n            return first + second"
    )
    run_asan(
        tmp_path,
        f"""class Box:
    pub value: string
    fn new(value: string):
        self.value = value
effect Choice:
    fn pick() -> int32:
        ...
fn choose() -> int32 & {{Choice}}:
    const Box {{ value }} = Box(`hello {{42}}`)
    let result = perform Choice.pick()
    print(value)
    return result
fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick():
            {handler}
    print(result)
""",
        "0\n" if abort else "hello 42\nhello 42\n3\n",
    )


@pytest.mark.parametrize("abort", [False, True])
def test_destructure_class_effect_result(tmp_path, abort):
    handler = (
        "abort 0"
        if abort
        else "let first = resume Box(`one {1}`)\n"
        "            let second = resume Box(`two {2}`)\n"
        "            return first + second"
    )
    run_asan(
        tmp_path,
        f"""class Box:
    pub value: string
    fn new(value: string):
        self.value = value
effect Choice:
    fn pick() -> Box:
        ...
fn choose() -> int32 & {{Choice}}:
    const Box {{ value }} = perform Choice.pick()
    print(value)
    return 1
fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick():
            {handler}
    print(result)
""",
        "0\n" if abort else "one 1\ntwo 2\n2\n",
    )


@pytest.mark.parametrize("abort", [False, True])
def test_inherited_generic_class_effect_result(tmp_path, abort):
    handler = (
        "abort 0"
        if abort
        else "let first = resume Child[string](`one {1}`)\n"
        "            let second = resume Child[string](`two {2}`)\n"
        "            return first + second"
    )
    run_asan(
        tmp_path,
        f"""class Base[T]:
    pub value: T
    fn new(value: T):
        self.value = value
class Child[U](Base[U]):
    fn new(value: U):
        super(value)
effect Choice:
    fn pick() -> Child[string]:
        ...
fn choose() -> int32 & {{Choice}}:
    const Base {{ value }} = perform Choice.pick()
    print(value)
    return 1
fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pick():
            {handler}
    print(result)
""",
        "0\n" if abort else "one 1\ntwo 2\n2\n",
    )
