"""`<`, `min`, `max`, `list.sort` and `compare` with the method of a class, as in 03-advanced/16g-comparable.sl."""

from __future__ import annotations

import random
from functools import cmp_to_key
from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, compile_program, run_program, run_with_asan

pytestmark = E2E_SKIP

ENTRY = """class Entry:
    pub rank: int32
    pub name: string

    pub fn new(rank: int32, name: string):
        self.rank = rank
        self.name = name

    pub fn compare(self, other: Self) -> int32:
        return self.rank.compare(other.rank)

    pub fn to_string(self) -> string:
        return `{self.name}{self.rank}`

fn entry(rank: int32, name: string) -> Entry:
    return Entry(rank, `{name}`)

"""


def check(tmp_path: Path, classes: str, body: list[tuple[str, str]], before: str = "") -> None:
    statements = "".join(f"    print({expression})\n" for expression, _ in body)
    run_with_asan(
        tmp_path, f"{classes}\nfn main() -> None:\n{before}{statements}", "".join(f"{value}\n" for _, value in body)
    )


def test_every_operation_uses_compare(tmp_path: Path) -> None:
    before = """    let low = entry(1, 'a')
    let high = entry(2, 'b')
    let twin = entry(1, 'c')
    let row: tuple[Entry, ...] = (low, high)
    let short: tuple[Entry, ...] = (low,)
    let pair = (low, 'x')
    let items = [high, low, entry(0, 'z'), twin]
    items.sort()
    let pairs = [(high, 1), (low, 2), (twin, 1)]
    pairs.sort()
"""
    body = [
        ("low < high", "true"),
        ("low < twin", "false"),
        ("low <= twin", "true"),
        ("low > high", "false"),
        ("high >= low", "true"),
        ("entry(1, 'x') < entry(2, 'y')", "true"),
        ("entry(1, 'x') < entry(2, 'y') <= entry(2, 'z') < entry(3, 'w')", "true"),
        ("entry(1, 'x') < entry(2, 'y') < entry(2, 'z') < entry(3, 'w')", "false"),
        ("low < entry(2, 'y') < high", "false"),
        ("min(high, low)", "a1"),
        ("min(low, twin)", "a1"),
        ("max(low, twin)", "a1"),
        ("max(entry(3, 'x'), entry(4, 'y'))", "y4"),
        ("max(...(low, high))", "b2"),
        ("low.compare(high)", "-1"),
        ("(low, 'x') < (twin, 'y')", "true"),
        ("pair <= (twin, 'x')", "true"),
        ("pair.compare((high, 'a'))", "-1"),
        ("min((entry(2, 'p'), 1), (entry(2, 'q'), 0))", "(q2, 0)"),
        ("row > short", "true"),
        ("row.compare((low, entry(3, 'x')))", "-1"),
        ("max(row, short)", "(a1, b2)"),
        ("items", "[z0, a1, c1, b2]"),
        ("pairs", "[(c1, 1), (a1, 2), (b2, 1)]"),
        ("any(low, high) < high", "any(true, false)"),
        ("low == twin", "false"),
        ("low == low", "true"),
    ]
    check(tmp_path, ENTRY, body, before)


def test_an_override_and_a_generic_class(tmp_path: Path) -> None:
    classes = """class Base:
    pub size: int32
    pub fn new(size: int32):
        self.size = size
    pub fn compare(self, other: Self) -> int32:
        return self.size.compare(other.size)
class Down(Base):
    pub override fn compare(self, other: Base) -> int32:
        return other.size.compare(self.size)
class Same(Base):
    pub extra: string = `x`
class Box[T: Comparable]:
    pub value: T
    pub fn new(value: T):
        self.value = value
    pub fn compare(self, other: Self) -> int32:
        return self.value.compare(other.value)
    pub fn best(self, others: list[T]) -> T:
        others.sort()
        return max(self.value, others.get(0))
fn largest[T: Comparable](values: list[T], first: T) -> T:
    let best = first
    for value in values:
        if value > best:
            best := value
    return best
fn sorted[T](values: list[T]) -> list[T]:
    values.sort()
    return values
protocol Ranked(Comparable):
    size: int32
fn first[T: Ranked](a: T, b: T) -> int32:
    return min(a, b).size
"""
    before = """    let one: Base = Down(1)
    let two: Base = Down(2)
"""
    body = [
        ("one < two", "false"),
        ("Down(1) < Down(2)", "false"),
        ("Same(1) < Same(2)", "true"),
        ("max(one, two).size", "1"),
        ("first(Same(4), Same(3))", "3"),
        ("largest([Same(1), Same(5)], Same(2)).size", "5"),
        ("largest([Down(1), Down(5)], Down(2)).size", "1"),
        ("Box(1) < Box(2)", "true"),
        ("Box(`b`) < Box(`a`)", "false"),
        ("Box(Box(`a`)) < Box(Box(`b`))", "true"),
        ("largest([Box(3), Box(4)], Box(1)).value", "4"),
        ("Box(`m`).best([`z`, `n`])", "n"),
        ("Box(Same(3)).best([Same(9), Same(5)]).size", "5"),
        ("largest([byte(200)], byte(3))", "200"),
        ("largest([2.5, 1.5], 0.0)", "2.5"),
        ("largest([`b`, `a`], ``)", "b"),
        ("largest([(1, `b`), (1, `c`)], (0, `z`))", "(1, c)"),
        ("sorted([byte(200), byte(3)])", "[3, 200]"),
        ("sorted([(2, `b`), (2, `a`), (1, `c`)])", "[(1, c), (2, a), (2, b)]"),
        ("sorted([Same(2), Same(1)]).get(0).size", "1"),
    ]
    check(tmp_path, classes, body, before)


def test_nan_follows_every_number_in_a_total_order(tmp_path: Path) -> None:
    before = """    let zero = 0.0
    let nan = zero / zero
    let one = 1.0
    let below = -0.0
    let values = [(nan, 1), (one, 2), (nan, 0), (zero, 3)]
    values.sort()
    let order: list[int32] = []
    for value in values:
        let (_, place) = value
        order.append(place)
"""
    body = [
        ("nan < one", "false"),
        ("one < nan", "false"),
        ("one.compare(nan)", "-1"),
        ("nan.compare(one)", "1"),
        ("nan.compare(nan)", "0"),
        ("zero.compare(below)", "0"),
        ("(one, 1) < (nan, 0)", "true"),
        ("(nan, 1) <= (nan, 1)", "true"),
        ("order", "[3, 2, 0, 1]"),
    ]
    check(tmp_path, "", body, before)


HOLDER = """class Node:
    pub rank: int32
    pub fn new(rank: int32):
        self.rank = rank
    pub fn compare(self, other: Self) -> int32:
        change()
        return self.rank.compare(other.rank)
class Home:
    pub nodes: list[Node] = [Node(3), Node(2), Node(1), Node(4)]
    pub one: Node = Node(1)
    pub two: Node = Node(2)
    pub pair: tuple[Node, int32] = (Node(1), 1)
let home = Home()
fn change() -> None:
    {change}
"""


@pytest.mark.parametrize(
    ("change", "body", "expected"),
    [
        ("home.nodes := []", "    home.nodes.sort()\n    print(home.nodes.len())\n", "0\n"),
        ("home.nodes := []", "    let nodes = home.nodes\n    nodes.sort()\n    print(nodes.get(0).rank)\n", "1\n"),
        ("home.one := Node(9)", "    print(home.one < home.two)\n    print(home.one.rank)\n", "true\n9\n"),
        ("home.two := Node(9)", "    print(max(home.one, home.two).rank)\n    print(home.two.rank)\n", "2\n9\n"),
        ("home.one := Node(9)", "    print(home.one.compare(home.two))\n", "-1\n"),
        ("home.two := Node(9)", "    print(home.one < home.two < Node(3))\n", "true\n"),
        (
            "home.pair := (Node(9), 9)",
            "    print(home.pair < (Node(2), 1))\n    print(home.pair.compare((Node(9), 8)))\n",
            "true\n1\n",
        ),
        ("home.pair := (Node(9), 9)", "    print(home.pair.compare((Node(2), 1)))\n", "-1\n"),
    ],
)
def test_a_method_replaces_what_is_compared(tmp_path: Path, change: str, body: str, expected: str) -> None:
    source = HOLDER.format(change=change) + "fn main() -> None:\n" + body
    run_with_asan(tmp_path, source, expected)


@pytest.mark.parametrize("change", ["home.nodes.append(Node(0))", "home.nodes.clear()", "home.nodes.sort()"])
def test_a_list_cannot_change_while_it_is_sorted(tmp_path: Path, change: str) -> None:
    source = tmp_path / "program.sl"
    source.write_text(HOLDER.format(change=change) + "fn main() -> None:\n    home.nodes.sort()\n")
    result = compile_program(source, tmp_path / "build", "--run")
    assert result.returncode != 0
    assert "cannot change a list while a method of its elements runs" in result.stderr


def test_effects_and_async_functions(tmp_path: Path) -> None:
    source = (
        ENTRY
        + """effect Ask:
    fn number(name: string) -> int32:
        ...
fn work(low: Entry) -> bool & {Ask}:
    let items = [entry(perform Ask.number('a'), 'x'), low]
    items.sort()
    let best = max(entry(perform Ask.number('b'), 'x'), low)
    let first = entry(perform Ask.number('c'), 'x') > low
    return low < entry(perform Ask.number('d'), 'x') and first and best > low and items.get(0) is low
async fn load(rank: int32) -> Entry:
    return entry(rank, 'l')
async fn main() -> None:
    let low = entry(1, 'a')
    let result = handle work(low):
        effect Ask.number(name) => resume 5
    print(result)
    print((await load(0)) < low)
    print(low < await load(0))
    print(max(await load(3), low))
    print((await load(1), 2) < (low, 3) )
    print(low <= (await load(2)) < await load(3))
"""
    )
    run_with_asan(tmp_path, source, "true\ntrue\nfalse\nl3\ntrue\ntrue\n")


def test_modules_agree_on_the_order_of_a_class(tmp_path: Path) -> None:
    (tmp_path / "ranks.sl").write_text("""module ranks
export class Rank:
    pub id: int32
    pub fn new(id: int32):
        self.id = id
    pub fn compare(self, other: Self) -> int32:
        return self.id.compare(other.id)
export fn before(a: Rank, b: Rank) -> bool:
    return a < b
export fn least[T: Comparable](values: list[T]) -> T:
    values.sort()
    return min(values.get(0), values.get(1))
export fn sort_all[T](values: list[T]) -> None:
    values.sort()
""")
    program = tmp_path / "program.sl"
    program.write_text("""from ranks import Rank, before, least, sort_all
class Reverse(Rank):
    pub override fn compare(self, other: Rank) -> int32:
        return other.id.compare(self.id)
class Own:
    pub text: string
    pub fn new(text: string):
        self.text = text
    pub fn compare(self, other: Self) -> int32:
        return self.text.compare(other.text)
fn main() -> None:
    print(`{before(Rank(1), Rank(2))} {before(Reverse(1), Reverse(2))}`)
    print(`{least([Reverse(1), Reverse(3), Reverse(2)]).id} {least([Own('b'), Own('a')]).text}`)
    let rows: list[Rank] = [Reverse(1), Reverse(2)]
    sort_all(rows)
    print(rows.get(0).id)
""")
    result = compile_program(program, tmp_path / "build", "--run")
    assert result.stdout == "true false\n3 a\n2\n", result.stderr


@pytest.mark.parametrize("seed", range(3))
def test_random_sorts_keep_equal_elements_in_place(tmp_path: Path, seed: int) -> None:
    """A stable sort of objects and tuples gives what Python's `sorted` gives."""
    rng = random.Random(seed)
    lines, expected = ["fn main() -> None:"], []
    for index in range(12):
        size = rng.choice([0, 1, 2, 3, 7, 16, 33])
        rows = [(rng.randint(-3, 3), rng.choice("abcde") + str(number)) for number in range(size)]
        text = ", ".join(f"entry({rank}, '{name}')" for rank, name in rows)
        lines += [f"    let e{index}: list[Entry] = [{text}]", f"    e{index}.sort()", f"    print(e{index})"]
        ordered = sorted(rows, key=lambda row: row[0])
        expected.append("[" + ", ".join(f"{name}{rank}" for rank, name in ordered) + "]")
        pairs = [(rank, rng.choice([[1], [1, 2], [0], []])) for rank, _ in rows]
        text = ", ".join(
            f"(entry({rank}, 'p'), {{}})".format(f"({', '.join(map(str, part))},)" if part else "()")
            for rank, part in pairs
        )
        if all(part for _, part in pairs):
            kind = "list[tuple[Entry, tuple[int32, ...]]]"
            lines += [f"    let p{index}: {kind} = [{text}]", f"    p{index}.sort()", f"    print(p{index})"]
            compare = cmp_to_key(lambda a, b: (a > b) - (a < b))
            shown = [
                f"(p{rank}, ({', '.join(map(str, part))}{',' if len(part) == 1 else ''}))"
                for rank, part in sorted(pairs, key=compare)
            ]
            expected.append("[" + ", ".join(shown) + "]")
    run_with_asan(tmp_path, ENTRY + "\n".join(lines) + "\n", "\n".join(expected) + "\n")


@pytest.mark.parametrize("use", ["low < high", "max(low, high).size", "[low, high].sort()", "(1, low) < (1, high)"])
def test_the_contract_of_the_method_holds_in_every_operation(tmp_path: Path, use: str) -> None:
    source = f"""class Size:
    pub size: int32
    pub fn new(size: int32):
        self.size = size
    pub fn compare(self, other: Self) -> int32:
        requires self.size >= 0 and other.size >= 0
        return self.size.compare(other.size)
fn use(low: Size, high: Size) -> None:
    {use if "sort" in use else f"print({use})"}
fn main() -> None:
    use(Size(1), Size(2))
    use(Size(-1), Size(2))
"""
    result = run_program(tmp_path, source, capture_native_output=True)
    assert result.returncode == -6
    assert result.stdout == ("" if "sort" in use else "2\n" if "max" in use else "true\n")
    assert "contract violated: requires self.size >= 0 and other.size >= 0" in result.stderr
