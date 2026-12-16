"""Calls with spreads and suspending operands for docs/examples/02-intermediate/18-destructuring.sl."""

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_asan, run_with_asan

pytestmark = [
    pytest.mark.e2e,
    E2E_SKIP,
]


@pytest.mark.parametrize(
    ("handler", "expected"),
    [
        ("return resume 1", "1\n3\n1\n"),
        (
            "let first = resume 1\n            let second = resume 2\n            return first + second",
            "1\n3\n2\n4\n2\n",
        ),
        ("abort 7", "7\n"),
    ],
)
def test_range_suspension_preserves_step_and_resumes(tmp_path, handler, expected):
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn next() -> int32:
        ...
fn calculate() -> int32 & {Choice}:
    let values = range(...(perform Choice.next(), 5, 2))
    for value in values:
        print(value)
    return 1
fn main() -> None:
    let result: int32 = handle calculate():
        effect Choice.next():
            HANDLER
    print(result)
""".replace("HANDLER", handler),
        expected,
    )


@pytest.mark.parametrize("argument", ["perform Choice.next(), 4", "...(perform Choice.next(), 4)"])
def test_direct_range_loop_with_suspending_argument(tmp_path, argument):
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn next() -> int32:
        ...
fn calculate() -> int32 & {Choice}:
    for value in range(ARGUMENT):
        print(value)
    return 1
fn main() -> None:
    let result: int32 = handle calculate():
        effect Choice.next() => resume 2
    print(result)
""".replace("ARGUMENT", argument),
        "2\n3\n1\n",
    )


@pytest.mark.parametrize(
    ("expression", "expected"),
    [("Pair(...perform Choice.pair()).left", "2\n"), ("Pair(...perform Choice.pair()).add(4)", "9\n")],
)
def test_effectful_constructor_spread_as_member_receiver(tmp_path, expression, expected):
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pair() -> tuple[int32, int32]:
        ...
class Pair:
    pub left: int32
    right: int32
    fn new(left: int32, right: int32):
        self.left = left
        self.right = right
    pub fn add(self, other: int32) -> int32:
        return self.left + self.right + other
fn choose() -> int32 & {Choice}:
    return EXPR
fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pair() => resume (2, 3)
    print(result)
""".replace("EXPR", expression),
        expected,
    )


def test_effectful_constructor_receiver_resumes_more_than_once(tmp_path):
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pair() -> tuple[int32, int32]:
        ...
class Pair:
    pub left: int32
    right: int32
    fn new(left: int32, right: int32):
        self.left = left
        self.right = right
fn choose() -> int32 & {Choice}:
    return Pair(...perform Choice.pair()).left
fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pair():
            resume (2, 3)
            return resume (4, 5)
    print(result)
""",
        "4\n",
    )


@pytest.mark.parametrize(
    ("expression", "expected"),
    [
        ("Pair(...perform Choice.pair()).left + 1", "3\n"),
        ("identity(Pair(...perform Choice.pair()).left)", "2\n"),
        ("Pair(...perform Choice.pair()).add(perform Choice.next())", "9\n"),
    ],
)
def test_suspending_constructor_receiver_inside_expression(tmp_path, expression, expected):
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pair() -> tuple[int32, int32]:
        ...
    fn next() -> int32:
        ...
class Pair:
    pub left: int32
    right: int32
    fn new(left: int32, right: int32):
        self.left = left
        self.right = right
    pub fn add(self, other: int32) -> int32:
        return self.left + self.right + other
fn identity(value: int32) -> int32:
    return value
fn choose() -> int32 & {Choice}:
    return EXPR
fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pair() => resume (2, 3)
        effect Choice.next() => resume 4
    print(result)
""".replace("EXPR", expression),
        expected,
    )


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        ("if Pair(...perform Choice.pair()).left > 1:\n        return 7\n    return 0", "7\n"),
        ("let (left, _) = (Pair(...perform Choice.pair()).left, 3)\n    return left", "2\n"),
    ],
)
def test_suspending_constructor_receiver_in_control_and_pattern(tmp_path, body, expected):
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn pair() -> tuple[int32, int32]:
        ...
class Pair:
    pub left: int32
    right: int32
    fn new(left: int32, right: int32):
        self.left = left
        self.right = right
fn choose() -> int32 & {Choice}:
    BODY
fn main() -> None:
    let result: int32 = handle choose():
        effect Choice.pair() => resume (2, 3)
    print(result)
""".replace("BODY", body),
        expected,
    )


@pytest.mark.parametrize("argument", ["perform Choice.next(), 4", "...(perform Choice.next(), 4)"])
def test_range_binding_with_suspending_argument(tmp_path, argument):
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn next() -> int32:
        ...
fn calculate() -> int32 & {Choice}:
    let values = range(ARGUMENT)
    return 1
fn main() -> None:
    let result: int32 = handle calculate():
        effect Choice.next() => resume 2
    print(result)
""".replace("ARGUMENT", argument),
        "1\n",
    )


@pytest.mark.parametrize("argument", ["perform Choice.next(), 4", "...(perform Choice.next(), 4)"])
def test_range_with_suspending_argument(tmp_path, argument):
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn next() -> int32:
        ...
fn calculate() -> int32 & {Choice}:
    let values = range(ARGUMENT)
    for value in values:
        print(value)
    return 1
fn main() -> None:
    let result: int32 = handle calculate():
        effect Choice.next() => resume 2
    print(result)
""".replace("ARGUMENT", argument),
        "2\n3\n1\n",
    )


@pytest.mark.parametrize(
    "statement",
    ["print(...perform Choice.empty(), 2)", "print(...(), perform Choice.next())"],
)
def test_print_mixed_spread_with_suspension(tmp_path, statement):
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn empty() -> tuple[]:
        ...
    fn next() -> int32:
        ...
fn calculate() -> None & {Choice}:
    STATEMENT
fn main() -> None:
    handle calculate():
        effect Choice.empty() => resume ()
        effect Choice.next() => resume 2
""".replace("STATEMENT", statement),
        "2\n",
    )


@pytest.mark.parametrize(
    ("handler", "expected"),
    [
        ("return resume ()", "hello\n1\n"),
        (
            "let first = resume ()\n            let second = resume ()\n            return first + second",
            "hello\nhello\n2\n",
        ),
        ("abort 7", "7\n"),
    ],
)
def test_print_mixed_spread_retains_managed_prefix(tmp_path, handler, expected):
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn empty() -> tuple[]:
        ...
fn calculate(text: string) -> int32 & {Choice}:
    print(text, ...perform Choice.empty())
    return 1
fn main() -> None:
    let text = input()
    let result: int32 = handle calculate(text):
        effect Choice.empty():
            HANDLER
    print(result)
""".replace("HANDLER", handler),
        expected,
        input_data="hello\n",
    )


@pytest.mark.parametrize(
    ("statement", "expected"),
    [
        ("print(...(perform Choice.next(),))", "2\n"),
        ("print(len(...(perform Choice.text(),)))", "5\n"),
    ],
)
def test_builtin_spread_with_suspending_operand(tmp_path, statement, expected):
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn next() -> int32:
        ...
    fn text() -> string:
        ...
fn calculate() -> None & {Choice}:
    STATEMENT
fn main() -> None:
    handle calculate():
        effect Choice.next() => resume 2
        effect Choice.text() => resume 'hello'
""".replace("STATEMENT", statement),
        expected,
    )


def test_effectful_method_spread_converts_element_before_default(tmp_path):
    run_asan(
        tmp_path,
        """effect Choice:
    fn next() -> int32:
        ...
class Box:
    pub fn combine(self, first: int64, second: int32, third: int64 = first) -> int64:
        return third
fn calculate(box: Box) -> int64 & {Choice}:
    return box.combine(...(perform Choice.next(),), second=perform Choice.next())
fn main() -> None:
    let box = Box()
    let result: int64 = handle calculate(box):
        effect Choice.next() => resume 2
    print(result)
""",
        "2\n",
    )


def test_effectful_method_spread_wraps_optional_element_before_default(tmp_path):
    run_asan(
        tmp_path,
        """effect Choice:
    fn next() -> int32:
        ...
class Box:
    pub fn combine(self, first: Option[int32], second: int32, third: Option[int32] = first) -> int32:
        return third ?? 0
fn calculate(box: Box) -> int32 & {Choice}:
    return box.combine(...(perform Choice.next(),), second=perform Choice.next())
fn main() -> None:
    let box = Box()
    let result: int32 = handle calculate(box):
        effect Choice.next() => resume 2
    print(result)
""",
        "2\n",
    )


@pytest.mark.parametrize(
    ("handler", "expected"),
    [
        ("return resume text", "hello\n"),
        ("let first = resume text\n            return resume text", "hello\n"),
        ("abort 'stop'", "stop\n"),
    ],
)
def test_effectful_method_spread_wraps_managed_optional(tmp_path, handler, expected):
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn text() -> string:
        ...
    fn next() -> int32:
        ...
class Box:
    pub fn combine(self, first: Option[string], second: int32, third: Option[string] = first) -> string:
        return third ?? 'fallback'
fn calculate(box: Box) -> string & {Choice}:
    return box.combine(...(perform Choice.text(),), second=perform Choice.next())
fn main() -> None:
    let box = Box()
    let text = input()
    let result: string = handle calculate(box):
        effect Choice.text():
            HANDLER
        effect Choice.next() => resume 2
    print(result)
""".replace("HANDLER", handler),
        expected,
        input_data="hello\n",
    )


def test_effectful_method_spread_with_all_arguments_explicit(tmp_path):
    run_asan(
        tmp_path,
        """effect Choice:
    fn next() -> int32:
        ...
class Box:
    pub fn combine(self, first: int32, second: int32) -> int32:
        return first * 10 + second
fn calculate(box: Box) -> int32 & {Choice}:
    return box.combine(...(perform Choice.next(),), second=perform Choice.next())
fn main() -> None:
    let box = Box()
    let result: int32 = handle calculate(box):
        effect Choice.next() => resume 2
    print(result)
""",
        "22\n",
    )


def test_junction_operation_result_across_resumes(tmp_path):
    run_asan(
        tmp_path,
        """effect Choice:
    fn next() -> any[int32]:
        ...
fn calculate() -> any[int32] & {Choice}:
    return perform Choice.next()
fn main() -> None:
    let result: any[int32] = handle calculate():
        effect Choice.next():
            let first = resume any(1, 2)
            print(first)
            return resume any(3, 4)
    print(result)
""",
        "any(1, 2)\nany(3, 4)\n",
    )


@pytest.mark.parametrize(
    ("handler", "expected"),
    [
        ("return resume 3", "any(4, 5)\n"),
        ("let first = resume 3\n            print(first)\n            return resume 4", "any(4, 5)\nany(5, 6)\n"),
        ("abort any(9)", "any(9)\n"),
    ],
)
def test_junction_in_spread_before_effectful_argument(tmp_path, handler, expected):
    run_asan(
        tmp_path,
        """effect Choice:
    fn next() -> int32:
        ...
fn combine(first: int32, second: int32) -> int32:
    return first + second
fn calculate() -> any[int32] & {Choice}:
    return combine(...(any(1, 2),), perform Choice.next())
fn main() -> None:
    let result: any[int32] = handle calculate():
        effect Choice.next():
            HANDLER
    print(result)
""".replace("HANDLER", handler),
        expected,
    )


@pytest.mark.parametrize(
    ("handler", "expected"),
    [
        ("return resume 3", "any('a', 'b')\n"),
        ("let first = resume 3\n            return resume 4", "any('a', 'b')\n"),
        ("abort any('stop')", "any('stop')\n"),
    ],
)
def test_managed_junction_in_spread_before_effectful_argument(tmp_path, handler, expected):
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn next() -> int32:
        ...
fn select(first: string, second: int32) -> string:
    return first
fn calculate(first: string, second: string) -> any[string] & {Choice}:
    return select(...(any(first, second),), perform Choice.next())
fn main() -> None:
    let first = input()
    let second = input()
    let result: any[string] = handle calculate(first, second):
        effect Choice.next():
            HANDLER
    print(result)
""".replace("HANDLER", handler),
        expected,
        input_data="a\nb\n",
    )


def test_effectful_method_spread_named_argument_and_default(tmp_path):
    run_asan(
        tmp_path,
        """effect Choice:
    fn next() -> int32:
        ...
class Box:
    pub fn combine(self, first: int32, second: int32, third: int32 = first + perform Choice.next()) -> int32:
        return first * 100 + second * 10 + third
fn calculate(box: Box) -> int32 & {Choice}:
    return box.combine(...(perform Choice.next(),), second=perform Choice.next())
fn main() -> None:
    let box = Box()
    let result: int32 = handle calculate(box):
        effect Choice.next() => resume 2
    print(result)
""",
        "224\n",
    )


def test_managed_method_spread_named_argument_and_default_across_resumes(tmp_path):
    run_with_asan(
        tmp_path,
        """effect Choice:
    fn text() -> string:
        ...
    fn next() -> int32:
        ...
class Box:
    pub fn combine(self, first: string, second: int32, third: string = first) -> string:
        return third
fn calculate(box: Box) -> string & {Choice}:
    return box.combine(...(perform Choice.text(),), second=perform Choice.next())
fn main() -> None:
    let box = Box()
    let text = input()
    let result: string = handle calculate(box):
        effect Choice.text():
            let first = resume text
            let second = resume text
            return second
        effect Choice.next() => resume 2
    print(result)
""",
        "hello\n",
        input_data="hello\n",
    )


@pytest.mark.parametrize(
    ("default", "expected"), [("first + second", "2325\n"), ("first + second + perform Choice.next()", "2327\n")]
)
def test_effectful_method_multi_spread_before_named_and_default(tmp_path, default, expected):
    run_asan(
        tmp_path,
        """effect Choice:
    fn next() -> int32:
        ...
class Box:
    pub fn combine(self, first: int32, second: int32, third: int32, fourth: int32 = DEFAULT) -> int32:
        return first * 1000 + second * 100 + third * 10 + fourth
fn calculate(box: Box) -> int32 & {Choice}:
    return box.combine(...(perform Choice.next(), 3), third=perform Choice.next())
fn main() -> None:
    let box = Box()
    let result: int32 = handle calculate(box):
        effect Choice.next() => resume 2
    print(result)
""".replace("DEFAULT", default),
        expected,
    )
