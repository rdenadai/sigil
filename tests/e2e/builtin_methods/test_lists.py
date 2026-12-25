"""List methods, for docs/examples/02-intermediate/08e-list-methods.sl."""

import pytest

from tests.e2e.builtin_methods.programs import PRELUDE, iterating_program, main_program
from tests.e2e.native_harness import E2E_SKIP, run_asan, run_program

pytestmark = [
    pytest.mark.e2e,
    E2E_SKIP,
]


def test_methods_change_the_elements(tmp_path) -> None:
    run_asan(
        tmp_path,
        main_program(
            "let values: list[int32] = [1, 2, 3]",
            "values.set(1, 20)",
            "values.insert(0, 10)",
            "values.insert(values.len(), 40)",
            "print(values)",
            "print(values.remove(1))",
            "print(values.remove(index=0))",
            "values.insert(value=7, index=1)",
            "print(values)",
            "values.reverse()",
            "print(values)",
            "print(values.contains(7))",
            "print(values.contains(8))",
            "print(values.pop() ?? 0)",
            "values.clear()",
            "print(values.pop() ?? -1)",
            "print(values.len())",
            "values.append(5)",
            "print(values)",
        ),
        "[10, 1, 20, 3, 40]\n1\n10\n[20, 7, 3, 40]\n[40, 3, 7, 20]\ntrue\nfalse\n20\n-1\n0\n[5]\n",
    )


@pytest.mark.parametrize(
    ("element", "values", "expected"),
    [
        pytest.param("byte", "[b'c', b'a', b'b']", ["97", "98", "99"], id="byte"),
        pytest.param("int8", "[int8(3), int8(-100), int8(100)]", ["-100", "3", "100"], id="int8"),
        pytest.param("int32", "[3, -7, 2, 3, 0, 9]", ["-7", "0", "2", "3", "3", "9"], id="int32"),
        pytest.param("int64", "[3, -5000000000, 5000000000]", ["-5000000000", "3", "5000000000"], id="int64"),
        pytest.param("float32", "[2.5, -1.5, 0.5]", ["-1.5", "0.5", "2.5"], id="float32"),
        pytest.param("float64", "[2.5, -1.5, 0.5]", ["-1.5", "0.5", "2.5"], id="float64"),
        pytest.param("char", "[c'z', c'\u00e9', c'a']", ["a", "z", "\u00e9"], id="char"),
        pytest.param(
            "string",
            "['b', '\u00e9', 'ab', '', 'a', 'a\\0b', '\\u{1F600}', '\\u{FFFD}']",
            ["", "a", "a\0b", "ab", "b", "\u00e9", "\ufffd", "\U0001f600"],
            id="string",
        ),
    ],
)
def test_sort_orders_each_element_type(tmp_path, element: str, values: str, expected: list[str]) -> None:
    run_asan(
        tmp_path,
        main_program(
            f"let values: list[{element}] = {values}", "values.sort()", "for value in values:", "    print(value)"
        ),
        "".join(f"{line}\n" for line in expected),
    )


def test_append_takes_an_element_of_the_same_list(tmp_path) -> None:
    """The elements move when the list grows. A large element does not fit in the buffer on the stack."""
    run_asan(
        tmp_path,
        """record Wide:
    name: string
    a: int64
    b: int64
    c: int64
    d: int64
    e: int64
    f: int64
    g: int64
    h: int64

fn main() -> None:
    let names = [`a{1}`]
    let wides = [Wide { name: `b{2}`, a: 1, b: 2, c: 3, d: 4, e: 5, f: 6, g: 7, h: 8 }]
    for index in 0..40:
        names.append(names.get(index))
        wides.append(wides.get(index))
    print(`{names.len()} {names.get(40)} {wides.len()} {wides.get(40).name} {wides.get(40).h}`)
""",
        "41 a1 41 b2 8\n",
    )


def test_sort_is_stable_and_places_nan_last(tmp_path) -> None:
    run_asan(
        tmp_path,
        main_program(
            "let zero: float64 = 0.0",
            "let one: float64 = 1.0",
            "let minus = zero * (zero - one)",
            "let nan = zero / zero",
            "let values: list[float64] = [nan, 1.0, zero, minus, nan, -2.0, minus]",
            "values.sort()",
            "for value in values:",
            "    print(value == value ? `{value} {one / value}` : 'nan')",
        ),
        "-2 -0.5\n0 inf\n-0 -inf\n-0 -inf\n1 1\nnan\nnan\n",
    )


def test_sort_orders_a_long_list(tmp_path) -> None:
    run_asan(
        tmp_path,
        main_program(
            "let values: list[int32] = []",
            "let next: int32 = 1",
            "for i in 0..1000:",
            "    next := (next * 137 + 29) % 1009",
            "    values.append(next)",
            "values.sort()",
            "let previous: int32 = -1",
            "let ordered = true",
            "for value in values:",
            "    if value < previous:",
            "        ordered := false",
            "    previous := value",
            "print(ordered)",
            "print(values.len())",
        ),
        "true\n1000\n",
    )


@pytest.mark.parametrize(
    ("element", "make"),
    [
        pytest.param("string", "text({})", id="string"),
        pytest.param("Entry", "entry({})", id="record"),
        pytest.param("Node", "Node(text({}))", id="class"),
        pytest.param("list[string]", "[text({})]", id="list"),
        pytest.param("map[string, string]", "{{text({}): 'v'}}", id="map"),
        pytest.param("tuple[string, int32]", "(text({}), 1)", id="tuple"),
        pytest.param("int32", "{}", id="scalar"),
    ],
)
def test_methods_own_each_element_once(tmp_path, element: str, make: str) -> None:
    one, two, three, four = (make.format(n) for n in (1, 2, 3, 4))
    run_asan(
        tmp_path,
        main_program(
            f"let values: list[{element}] = [{one}, {two}, {three}]",
            f"let kept = {four}",
            "values.set(0, kept)",
            f"values.set(1, {four})",
            "values.set(0, values.get(2))",
            "values.set(0, values.get(0))",
            "for i in 0..10:",
            "    values.insert(1, kept)",
            "values.insert(0, values.remove(1))",
            "let removed = values.remove(0)",
            "values.remove(0)",
            "values.append(removed)",
            "let last = values.pop()",
            "values.pop()",
            f"let fallback = values.pop() ?? {one}",
            "values.reverse()",
            "print(values.len())",
            "values.clear()",
            "print(values.len())",
            f"let missing = values.pop() ?? {one}",
            "values.append(missing)",
        ),
        "9\n0\n",
    )


def test_receivers_and_arguments(tmp_path) -> None:
    run_asan(
        tmp_path,
        f"""{PRELUDE}class Store:
    items: list[string]

    fn new(items: list[string]):
        self.items = items

fn same(items: list[string]) -> list[string]:
    return items

fn take_last[T](items: list[T], fallback: T) -> T:
    items.insert(0, fallback)
    return items.pop() ?? fallback

fn main() -> None:
    let store = Store([text(1), text(2), text(3)])
    store.items.insert(0, text(0))
    print(store.items.remove(1))
    same(store.items).reverse()
    print(store.items)
    let maybe: Option[list[string]] = store.items
    print(maybe?.remove(0) ?? 'none')
    print(maybe?.pop() ?? 'none')
    maybe?.sort()
    print(maybe?.contains('t2') ?? false)
    let pair: tuple[int64, string] = (0, text(9))
    store.items.set(...pair)
    print(store.items)
    print(take_last(store.items, text(5)))
    print(take_last([1, 2], 3))
    let nested: list[Option[string]] = [text(7), None]
    let inner = nested.pop()
    print(nested.len())
""",
        "t1\n[t3, t2, t0]\nt3\nt0\ntrue\n[t9]\nt9\n2\n1\n",
    )


@pytest.mark.parametrize(
    "line",
    [
        "values.set(2, 1)",
        "values.set(-1, 1)",
        "values.insert(3, 1)",
        "values.insert(-1, 1)",
        "values.remove(2)",
        "values.remove(-1)",
    ],
)
def test_invalid_indexes_trap(tmp_path, line: str) -> None:
    result = run_program(tmp_path, main_program("let values: list[int32] = [1, 2]", line, "print('unreachable')"))

    assert result.returncode == 1
    assert "out of range for length 2" in result.stderr
    assert "unreachable" not in result.stdout


@pytest.mark.parametrize("call", ["set(0, 1)", "insert(0, 1)", "remove(0)", "pop()", "sort()", "reverse()", "clear()"])
def test_frozen_lists_trap(tmp_path, call: str) -> None:
    result = run_program(
        tmp_path,
        main_program("let frozen: tuple[list[int32], int32] = ([1], 1)", "let (values, _) = frozen", f"values.{call}")
        + "    print('unreachable')\n",
    )

    assert result.returncode != 0
    assert "unreachable" not in result.stdout


ITERATED = [
    "let empty: list[int32] = []",
    "let values: list[int32] = [1, 2, 2, 1]",
    "let ordered: list[int32] = [1, 2, 3]",
]


@pytest.mark.parametrize("line", ["values.set(0, 1)", "values.reverse()", "ordered.sort()", "empty.clear()"])
def test_calls_without_effect_keep_iterators_valid(tmp_path, line: str) -> None:
    result = run_program(tmp_path, iterating_program(ITERATED, line))

    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize(
    "line",
    [
        "values.set(0, 5)",
        "values.insert(0, 1)",
        "values.remove(0)",
        "values.pop()",
        "values.sort()",
        "ordered.reverse()",
        "values.clear()",
    ],
)
def test_changes_invalidate_iterators(tmp_path, line: str) -> None:
    result = run_program(tmp_path, iterating_program(ITERATED, line))

    assert result.returncode != 0
    assert "source_mutated" in result.stderr


def test_contains_compares_record_elements_by_content(tmp_path) -> None:
    run_asan(
        tmp_path,
        """record Point:
    x: int32
    name: string

record Box[T]:
    value: T

fn has[T](items: list[T], item: T) -> bool:
    return items.contains(item)

fn main() -> None:
    let items: list[Point] = [Point { x: 1, name: `a{1}` }]
    print(items.contains(Point { x: 1, name: 'a1' }))
    print(items.contains(Point { x: 1, name: 'b' }))
    let boxes: list[Box[string]] = [Box { value: 'q' }]
    print(boxes.contains(Box { value: 'q' }))
    let fixed: array[Point, 1] = ![Point { x: 2, name: 'z' }]
    print(fixed.contains(Point { x: 2, name: 'z' }))
    print(has(items, Point { x: 1, name: 'a1' }))
""",
        "true\nfalse\ntrue\ntrue\ntrue\n",
    )


def test_get_reports_invalid_index(tmp_path) -> None:
    result = run_program(tmp_path, main_program("let values: list[int32] = [1, 2]", "print(values.get(99))"))
    assert result.returncode == 1
    assert "list.get: index 99 out of range for length 2" in result.stderr


def test_contains_searches_every_kind_of_element(tmp_path) -> None:
    source = """\
enum E:
    A
    B { n: int32 }
record R:
    n: int32
class C:
    pub n: int32
    fn new(n: int32):
        self.n = n
    pub fn equals(self, other: C) -> bool:
        return self.n == other.n
    pub fn hash(self) -> int64:
        return hash(self.n)
fn has[T](xs: list[T], x: T) -> bool:
    return xs.contains(x) and x in xs
fn find[T, S: Container[T]](xs: S, x: T) -> bool:
    return x in xs
class Box[T]:
    pub items: list[T]
    fn new(items: list[T]):
        self.items = items
    pub fn has(x: T) -> bool:
        return self.items.contains(x)
fn main() -> None:
    let pairs = [(1, 'a'), (2, `b{1}`)]
    print(pairs.contains((1, 'a')))
    print(pairs.contains((2, 'b1')))
    print(pairs.contains((2, 'b')))
    let deep: list[list[int64]] = [[1], [2, 3]]
    print(deep.contains([2, 3]))
    print(deep.contains([]))
    let maybe: list[Option[string]] = [None, `x{1}`]
    print(maybe.contains(None))
    print(maybe.contains('x1'))
    print(maybe.contains('x'))
    let either: list[Union[int32, string]] = [1, `y{2}`]
    print(either.contains(1))
    print(either.contains('y2'))
    print(either.contains('y'))
    let maps = [{'a': [1]}, {'b': [2]}]
    print(maps.contains({'b': [2]}))
    print(maps.contains({'b': [3]}))
    let sets = [{1, 2}, {3}]
    print(sets.contains({2, 1}))
    let grid: array[array[int32, 2], 2] = ![![1, 2], ![3, 4]]
    print(grid.contains(![3, 4]))
    print(grid.contains(![4, 3]))
    let objects = [[C(1)], [C(2), C(3)]]
    print(objects.contains([C(2), C(3)]))
    let mixed: list[tuple[C, Option[E]]] = [(C(1), None), (C(2), E.B { n: 4 })]
    print(mixed.contains((C(2), E.B { n: 4 })))
    print(mixed.contains((C(2), None)))
    let tup: tuple[tuple[int32, string], ...] = ((1, 'a'), (2, 'b'))
    print(tup.contains((2, 'b')))
    print(has(pairs, (1, 'a')))
    print(has(deep, [int64(1)]))
    print(find(pairs, (9, 'a')))
    print(Box([[1], [2]]).has([2]))
    print(pairs.contains(value = (1, 'a')))
    let results: list[Result[int32, string]] = [Ok(1), Err(`e{1}`)]
    print(results.contains(Err('e1')))
    print(results.contains(Ok(2)))
"""
    expected = "true\ntrue\nfalse\ntrue\nfalse\ntrue\ntrue\nfalse\ntrue\ntrue\nfalse\ntrue\nfalse\ntrue\n"
    expected += "true\nfalse\ntrue\ntrue\nfalse\ntrue\ntrue\ntrue\nfalse\ntrue\ntrue\ntrue\nfalse\n"
    run_asan(tmp_path, source, expected)
