"""Loops, pipelines, spreads, `reversed` and `in` with the methods of a class, as in 03-advanced/16h-iterable.sl."""

from __future__ import annotations

from pathlib import Path
from textwrap import dedent

import pytest

from tests.e2e.native_harness import E2E_SKIP, compile_program, run_program, run_with_asan

pytestmark = E2E_SKIP

SHELF = """class Book:
    pub title: string
    pub fn new(title: string):
        self.title = `{title}`
    pub fn equals(self, other: Self) -> bool:
        return self.title == other.title
    pub fn to_string(self) -> string:
        return self.title

class Shelf:
    pub books: list[Book] = []
    pub fn new(titles: list[string]):
        for title in titles:
            self.books.append(Book(title))
    pub fn iter(self) -> Iterator[Book]:
        try:
            yield from self.books
        finally:
            print('closed')
    pub fn reversed(self) -> Iterator[Book]:
        return reversed(self.books)
    pub fn contains(self, value: Book) -> bool:
        return value in self.books
    pub fn len(self) -> int64:
        return self.books.len()
    pub fn get(self, index: int64) -> Book:
        return self.books.get(index)

"""


def check(tmp_path: Path, source: str, expected: str) -> None:
    run_with_asan(tmp_path, SHELF + dedent(source), dedent(expected).lstrip("\n"))


def test_loops_over_an_object(tmp_path: Path) -> None:
    source = """
    fn first(shelf: Shelf) -> Result[Book, PipelineError]:
        for book in shelf:
            return Ok(book)
        return Ok(Book('none'))

    fn main() -> Result[None, PipelineError]:
        let shelf = Shelf(['a', 'b', 'c'])
        for book in shelf:
            if book.title == 'b':
                continue
            print(book)
        for index, book in Shelf(['x', 'y']):
            print(`{index} {book}`)
            break
        print(try first(shelf))
        for outer in shelf:
            for inner in reversed(shelf):
                print(`{outer}{inner}`)
                break
            shelf := Shelf(['z'])
        return Ok(None)
    """
    check(
        tmp_path,
        source,
        """
        a
        c
        closed
        0 x
        closed
        closed
        a
        ac
        bz
        cz
        closed
        """,
    )


def test_every_use_of_an_iterable(tmp_path: Path) -> None:
    source = """
    class Box[T]:
        pub items: list[T]
        pub fn new(items: list[T]):
            self.items = items
        pub fn iter(self) -> Iterator[T]:
            return iter(self.items)

    class Double(Box[string]):
        pub fn new(item: string):
            super([item])
        pub override fn iter(self) -> Iterator[string]:
            yield from self.items
            yield from self.items

    fn listed[E, T: Iterable[E]](values: T) -> Result[list[E], PipelineError]:
        return Ok([...values])

    fn joined(values: Iterable[string]) -> Result[string, PipelineError]:
        let text = ''
        for value in values:
            text := `{text}{value}`
        return Ok(text)

    fn main() -> Result[None, PipelineError]:
        let shelf = Shelf(['a', 'b'])
        print(try to_list(shelf))
        print(try (shelf |> transform(lambda book => `<{book}>`) |> to_list()))
        print(try (Shelf(['a', 'b']) |> skip(1) |> take(1) |> to_list()))
        print(try (shelf |> filter(lambda book => book.title == 'b') |> to_list))
        print(try (shelf |> reduce('', lambda text: string, book: Book -> string => `{text}{book}`)))
        let _ = Shelf(['q']) |> each(lambda book => print(book))
        print([Book('0'), ...shelf, ...reversed(shelf), ...Shelf([])])
        print(try listed(shelf))
        print(try listed(Double(`{1}x`)))
        print(try listed([Book('l')]))
        print(try listed({'k': Book('v')}))
        print(try listed('añ'))
        print(try joined(Double('d')))
        print(try joined(Box(['e', 'f'])))
        return Ok(None)
    """
    closed = "closed\n"
    expected = (
        f"{closed}[a, b]\n{closed}[<a>, <b>]\n{closed}[b]\n{closed}[b]\n{closed}ab\nq\n{closed}"
        f"{closed}{closed}[0, a, b, b, a]\n{closed}[a, b]\n[1x, 1x]\n[l]\n[(k, v)]\n['a', U+00F1]\ndd\nef\n"
    )
    check(tmp_path, source, expected)


def test_reversed_covers_every_built_in_type(tmp_path: Path) -> None:
    source = """
    fn back[E, T: Reversible[E]](values: T) -> Result[list[E], PipelineError]:
        return to_list(reversed(values))

    fn main() -> Result[None, PipelineError]:
        let fixed: array[bool, 2] = ![true, false]
        let row: tuple[Book, ...] = (Book('a'), Book('b'))
        let low: int64 = -9223372036854775808
        let high: int64 = 9223372036854775807
        let empty: list[Book] = []
        print(try back([Book('x'), Book('y')]))
        print(try back(fixed))
        print(try back(row))
        print(try back('zñ€'))
        print(try back(''))
        print(try back(empty))
        print(try back(0..4))
        print(try back(0..=4))
        print(try back(range(0, 10, 4)))
        print(try back(range(10, 0, -3)))
        print(try back(range(3, 3)))
        print(try back(range(3, 0)))
        print(try back(range(low, high, high)))
        print(try back(range(high, low, low)))
        print(try to_list(reversed([1, 2, 3]) |> take(2)))
        let values = [1, 2]
        for value in reversed(values):
            print(value)
            values.append(value)
        return Ok(None)
    """
    result = run_program(tmp_path, SHELF + dedent(source), capture_native_output=True)
    expected = """
        [y, x]
        [false, true]
        [b, a]
        [U+20AC, U+00F1, 'z']
        []
        []
        [3, 2, 1, 0]
        [4, 3, 2, 1, 0]
        [8, 4, 0]
        [1, 4, 7, 10]
        []
        []
        [9223372036854775806, -1, -9223372036854775808]
        [-1, 9223372036854775807]
        [3, 2]
        2
        """
    assert result.stdout == dedent(expected).lstrip("\n"), result.stderr
    source = source.replace("            values.append(value)\n", "")
    check(tmp_path, source, expected.rstrip() + "\n        1\n")


def test_a_loop_releases_the_range_that_a_method_returns(tmp_path: Path) -> None:
    source = """class Pages:
    pub every: range[int32] = 0..3

    pub fn first(self) -> range[int32]:
        return 0..2

fn count(pages: Pages) -> int32:
    let total = 0
    for page in pages.first():
        total += page
    for page in pages.every:
        total += page
    return total

fn main() -> None:
    let pages = Pages()
    for turn in 0..3:
        print(count(pages))
"""
    run_with_asan(tmp_path, source, "4\n4\n4\n")


def test_reversed_ranges_match_the_forward_ones(tmp_path: Path) -> None:
    ranges = [(start, stop, step) for start in range(-3, 4) for stop in range(-3, 4) for step in (-3, -2, -1, 1, 2, 3)]
    calls = "".join(f"    try show(range({start}, {stop}, {step}))\n" for start, stop, step in ranges)
    source = f"""fn show[T: Reversible[int32]](values: T) -> Result[None, PipelineError]:
    print([...reversed(values)])
    return Ok(None)

fn main() -> Result[None, PipelineError]:
{calls}    return Ok(None)
"""
    result = run_program(tmp_path, source, capture_native_output=True)
    assert result.stdout == "".join(f"{[*reversed(range(*bounds))]}\n" for bounds in ranges), result.stderr


def test_in_calls_contains(tmp_path: Path) -> None:
    source = """
    class Every:
        pub fn contains(self, value: Union[int32, string]) -> bool:
            return true

    class Missing:
        pub fn contains(self, value: Option[Book]) -> bool:
            return value is None

    fn has[E, T: Container[E]](values: T, value: E) -> bool:
        return value in values

    fn book(title: string) -> Book:
        print(`needle {title}`)
        return Book(title)

    fn shelf() -> Shelf:
        print('container')
        return Shelf(['a', 'b'])

    fn main() -> None:
        print(book('a') in shelf())
        print(book('c') not in shelf())
        print(1 in Every())
        print(`{1}` in Every())
        print(Book('a') in Missing())
        print(None in Missing())
        let values: Container[Book] = Shelf(['a'])
        print(Book('a') in values and Book('b') not in values)
        print(has(Shelf(['a']), Book('a')))
        print(has([Book('a')], Book('b')))
        print(has('text', 'ex'))
        print(has({'k': 1}, 'k'))
        let row: tuple[Book, ...] = (Book('a'), Book('b'))
        print(has(row, Book('b')))
        print(Book('c') in row)
        print(row.get(1))
        print(row.contains(Book('a')))
    """
    check(
        tmp_path,
        source,
        """
        needle a
        container
        true
        needle c
        container
        true
        true
        true
        false
        true
        true
        true
        false
        true
        true
        true
        false
        b
        true
        """,
    )


def test_in_converts_the_value_as_a_call_does(tmp_path: Path) -> None:
    source = """type Step = int32 where value > 0

class Steps:
    pub fn contains(self, value: list[Step]) -> bool:
        return value.get(0) == 1
class Pairs:
    pub fn contains(self, value: tuple[string, Step]) -> bool:
        return last(value) == 1
fn last(pair: tuple[string, Step]) -> Step:
    let (_, step) = pair
    return step
class Wide:
    pub fn contains(self, value: list[int64]) -> bool:
        return value.get(0) == 1
class Held[T]:
    pub value: T
    pub fn new(value: T):
        self.value = value
    pub fn contains(self, value: Option[T]) -> bool:
        return value is None
class Below(Held[tuple[Step, int64]]):
    pub level: Step = 2
class Both:
    pub fn contains(self, value: Union[string, int64]) -> bool:
        return match value:
            text: string => text == 'a'
            number: int64 => number == 4

fn bound[T: Container[list[Step]]](steps: T, step: Step) -> bool:
    return [1] in steps and [step] not in steps

fn held(steps: Container[list[Step]]) -> bool:
    return [1] in steps

fn main() -> None:
    let step: Step = 2
    print((bound(Steps(), step), held(Steps()), [1] in Wide()))
    print((('x', step) in Pairs(), ('x', 1) in Pairs()))
    print(((step, 2) in Below((1, 1)), None in Below((1, 1))))
    print(('a' in Both(), 4 in Both(), int64(5) in Both()))
"""
    check(tmp_path, source, "(true, true, true)\n(false, true)\n(false, true)\n(true, true, false)\n")


def test_in_with_a_junction_calls_contains_for_each_member(tmp_path: Path) -> None:
    source = """class Box[T]:
    pub items: list[T]
    pub fn new(items: list[T]):
        self.items = items
    pub fn contains(self, item: T) -> bool:
        return item in self.items
class Mixed:
    pub fn contains(self, value: Union[string, int32]) -> bool:
        return match value:
            text: string => text == 'a'
            number: int32 => number == 3

fn some[T: Equatable](box: Box[T], first: T, second: T) -> bool:
    return any(first, second) in box and not (all(first, second) in box)

effect Ask:
    fn name(n: int32) -> string:
        ...

fn asks(box: Box[string]) -> string & {Ask}:
    return match perform Ask.name(1):
        name if any(name, perform Ask.name(2)) in all(box, box) => `{name}!`
        _ => 'none'

fn main() -> None:
    print((some(Box([1, 2]), 2, 5), some(Box(['a']), 'z', 'b')))
    print(any(1, 3) in Mixed())
    print(3 not in any(Mixed(), Mixed()))
    print(any('q', all('a', 3)) in Mixed())
    let answer: string = handle asks(Box(['k2'])):
        effect Ask.name(n):
            let first: string = resume `k{n}`
            let second: string = resume 'k0'
            return `{first} {second}`
    print(answer)
"""
    expected = "(true, false)\nany(false, true)\nany(false, false)\nany(false, all(true, true))\nk1! none k0! none\n"
    check(tmp_path, source, expected)


def test_spread_of_every_built_in_type(tmp_path: Path) -> None:
    source = """
    fn main() -> None:
        let fixed: array[bool, 2] = ![true, false]
        let row: tuple[Book, ...] = (Book('a'), Book('b'))
        print([...fixed, true])
        print([...row, Book('c')])
        print([...{Book('x').title}])
        print([...'hé'])
        print([...(1..4), ...range(7, 5, -1)])
        let wide: list[int64] = [...{1}, ...(0..2)]
        print(wide)
        let maybe: list[Option[string]] = [...{`q{1}`}, None]
        print(maybe)
        let mixed: list[Union[int32, string]] = [...{1}, 'a']
        print(mixed)
    """
    check(
        tmp_path,
        source,
        """
        [true, false, true]
        [a, b, c]
        [x]
        ['h', U+00E9]
        [1, 2, 3, 7, 6]
        [1, 0, 1]
        [q1, None]
        [1, a]
        """,
    )


def test_a_cursor_is_shared_with_the_loop_that_reads_it(tmp_path: Path) -> None:
    source = """
    fn total[E, T: Iterable[E]](values: T) -> Result[int32, PipelineError]:
        let count = 0
        for value in values:
            count := count + 1
        return Ok(count)

    fn main() -> Result[None, PipelineError]:
        let words = [`a{1}`, `b{2}`, `c{3}`]
        let cursor = iter(words)
        print(next(cursor))
        print(try total(cursor))
        print(try total(cursor))
        print(next(cursor))
        print(try total(iter(words)))
        return Ok(None)
    """
    check(tmp_path, source, "Ok(a1)\n2\n0\nOk(None)\n3\n")


def test_a_collection_that_changes_ends_the_loop(tmp_path: Path) -> None:
    source = """
    class Bag:
        pub items: list[string]
        pub fn new(items: list[string]):
            self.items = items
        pub fn iter(self) -> Iterator[string]:
            return iter(self.items)

    fn grow(bag: Bag) -> Result[None, PipelineError]:
        for item in bag:
            print(item)
            bag.items.append(`{item}!`)
        return Ok(None)

    fn main() -> None:
        let bag = Bag(['a', 'b'])
        match grow(bag):
            Ok(_) => print('done')
            Err(_) => print('changed')
        print(bag.items)
    """
    check(tmp_path, source, "a\nchanged\n[a, b, a!]\n")


def test_iter_can_perform_effects(tmp_path: Path) -> None:
    source = """
    effect Log:
        fn log(text: string) -> None:
            ...

    class Feed:
        pub fn iter(self) -> Iterator[string] & {Log}:
            perform Log.log('open')
            return iter([`a{1}`, 'b'])

    fn read(feed: Feed) -> Result[int32, PipelineError] & {Log}:
        let count = 0
        for item in feed:
            perform Log.log(item)
            count := count + 1
        let items = ['0', ...feed]
        print(items)
        print(try (feed |> transform(lambda item => `<{item}>`) |> to_list()))
        return Ok(count)

    fn main() -> None:
        let result = handle read(Feed()):
            effect Log.log(text) => resume None
        print(result)
    """
    check(tmp_path, source, "[0, a1, b]\n[<a1>, <b>]\nOk(2)\n")


def test_an_async_function_loops_over_an_object(tmp_path: Path) -> None:
    source = """
    async fn title(book: Book) -> string:
        return book.title

    async fn read(shelf: Shelf) -> Result[int32, PipelineError]:
        let count = 0
        for book in shelf:
            print(await title(book))
            count := count + 1
        print(Book('a') in shelf)
        print([...shelf])
        return Ok(count)

    async fn main() -> None:
        print(await read(Shelf(['a', 'b'])))
    """
    check(tmp_path, source, "a\nb\nclosed\ntrue\nclosed\n[a, b]\nOk(2)\n")


def test_persistent_collections_are_iterable(tmp_path: Path) -> None:
    source = """
    from std.data.collections import PersistentMap, PersistentSet, PersistentVector

    fn ends[T: Sequence[string]](values: T, value: string) -> Result[None, PipelineError]:
        let back = [...reversed(values)]
        print(`{len(values)} {back.len()} {back.get(0)} {values.get(0)} {value in values}`)
        return Ok(None)

    fn main() -> Result[None, PipelineError]:
        let words = PersistentVector[string]([])
        for number in 0..1060:
            words := words.append(`w{number}`)
        try ends(words, 'w1059')
        try ends(words.pop(), 'w1059')
        try ends(['a', 'b'], 'b')
        let expected = 1059
        for word in reversed(words):
            assert word == `w{expected}`
            expected := expected - 1
        print(expected)
        print([...reversed(PersistentVector[int32]([]))])
        for entry in PersistentMap[string, int32]({'a': 1}).iter():
            print(`{entry.key} {entry.value}`)
        print('a' in PersistentMap[string, int32]({'a': 1}))
        let names: Collection[string] = PersistentSet[string]({'n'})
        print(`{len(names)} {'n' in names} {'m' in names}`)
        return Ok(None)
    """
    check(
        tmp_path,
        source,
        "1060 1060 w1059 w0 true\n1059 1059 w1058 w0 false\n2 2 b a true\n-1\n[]\na 1\ntrue\n1 true false\n",
    )


def test_an_iterable_of_another_module(tmp_path: Path) -> None:
    (tmp_path / "shelves.sl").write_text(
        dedent("""
        export class Names:
            pub names: list[string]
            pub fn new(names: list[string]):
                self.names = names
            pub fn iter(self) -> Iterator[string]:
                yield from self.names
            pub fn contains(self, value: string) -> bool:
                return value in self.names

        export fn count[E, T: Iterable[E]](values: T) -> Result[int32, PipelineError]:
            let total = 0
            for value in values:
                total := total + 1
            return Ok(total)
        """)
    )
    source = """
    from shelves import Names, count

    fn main() -> Result[None, PipelineError]:
        let names = Names([`a{1}`, 'b'])
        for name in names:
            print(name)
        print(try count(names))
        print(try count([1]))
        print('b' in names)
        return Ok(None)
    """
    run_with_asan(tmp_path, dedent(source), "a1\nb\n2\n1\ntrue\n")


@pytest.mark.parametrize("name", ["reversed", "iter", "Iterable", "Container"])
def test_a_program_can_use_the_names(tmp_path: Path, name: str) -> None:
    source = f"fn {name}(value: int32) -> int32:\n    return value + 1\n\nfn main() -> None:\n    print({name}(1))\n"
    result = run_program(tmp_path, source, capture_native_output=True)
    assert result.stdout == "2\n", result.stderr


def test_a_program_without_the_protocols_calls_nothing_new(tmp_path: Path) -> None:
    program = tmp_path / "program.sl"
    program.write_text("fn main() -> None:\n    for value in [1, 2]:\n        print(value in [...[1], 2])\n")
    result = compile_program(program, tmp_path / "build")
    assert result.returncode == 0, result.stderr
    text = (tmp_path / "build/program.ll").read_text()
    assert "sigil_iterator" not in text and "contains" in text
