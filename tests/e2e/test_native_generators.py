"""Native generator coverage for docs/examples/04-expert/21b-generators.sl."""

from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_program, run_with_asan


@E2E_SKIP
def test_early_break_releases_the_generator_once(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """fn words(prefix: string) -> Iterator[string]:
    let names: list[string] = ['a', 'b', 'c']
    try:
        for name in names:
            let word: string = `{prefix}{name}`
            yield word
    finally:
        print(`cleanup {prefix}`)

fn main() -> Result[None, PipelineError]:
    for word in words('x-'):
        print(word)
        if word == 'x-b':
            break
    let unused = words('never-')
    let started = words('y-')
    let first = try next(started)
    print(first ?? 'none')
    return Ok(None)
""",
        "x-a\nx-b\ncleanup x-\ny-a\ncleanup y-\n",
    )


@E2E_SKIP
def test_nested_generators_and_delegation(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """fn numbers(limit: int32) -> Iterator[int32]:
    let current: int32 = 0
    loop current < limit:
        yield current
        current := current + 1

fn doubled(limit: int32) -> Iterator[int32]:
    for value in numbers(limit):
        yield value * 2

fn chained(values: list[int32]) -> Iterator[int32]:
    yield from values
    yield from doubled(2)
    yield from range(7, 9)

fn main() -> Result[None, PipelineError]:
    for value in chained([10, 11]):
        print(value)
    for value in chained([1]) |> take(2):
        print(value)
    let cursor = doubled(5)
    let first = try next(cursor)
    print(first ?? -1)
    print(try to_list(cursor))
    return Ok(None)
""",
        "10\n11\n0\n2\n7\n8\n1\n0\n0\n[2, 4, 6, 8]\n",
    )


@E2E_SKIP
def test_generators_over_managed_values(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """record Point:
    x: int32
    y: int32

class Bag:
    items: list[string]

    fn new(items: list[string]):
        self.items = items

    fn tagged(self, tag: string) -> Iterator[string]:
        for item in self.items:
            yield `{tag}:{item}`

fn points(count: int32) -> Iterator[Point]:
    for index in range(count):
        yield Point { x: index, y: index * 10 }

fn rows() -> Iterator[list[string]]:
    yield ['a', 'b']
    yield []

fn repeat[T](value: T, count: int32) -> Iterator[T]:
    for index in range(count):
        yield value

fn main() -> Result[None, PipelineError]:
    for point in points(2):
        print(point.y)
    for row in rows():
        print(row)
    let tags = Bag(['p', 'q']).tagged('t')
    for tag in tags:
        print(tag)
    for word in repeat('w', 2):
        print(word)
    for value in repeat(3, 1):
        print(value)
    let base: int32 = 5
    fn offsets(count: int32) -> Iterator[int32]:
        for index in range(count):
            yield base + index
    for value in offsets(2):
        print(value)
    return Ok(None)
""",
        "0\n10\n[a, b]\n[]\nt:p\nt:q\nw\nw\n3\n5\n6\n",
    )


@E2E_SKIP
def test_source_change_between_pulls_is_a_sticky_error(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn each(values: list[int32]) -> Iterator[int32]:
    for value in values:
        yield value

fn main() -> Result[None, PipelineError]:
    let values: list[int32] = [1, 2, 3]
    let cursor = each(values)
    let first = try next(cursor)
    print(first ?? 0)
    values.append(4)
    match next(cursor):
        Ok(value) => print('unexpected')
        Err(error) => print('changed')
        _ => print('unexpected')
    match next(cursor):
        Ok(value) => print('unexpected')
        Err(error) => print('still changed')
        _ => print('unexpected')
    for value in cursor:
        print(value)
    return Ok(None)
""",
        capture_native_output=True,
    )

    assert result.returncode == 1, result.stderr
    assert result.stdout == "1\nchanged\nstill changed\n"
    assert "source_mutated" in result.stderr


@E2E_SKIP
def test_generator_that_pulls_itself_traps(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """class Holder:
    cursors: list[Iterator[int32]] = []

    fn new():
        self.cursors := []

    fn values(self) -> Iterator[int32]:
        yield 1
        for cursor in self.cursors:
            for value in cursor:
                yield value

fn main() -> Result[None, PipelineError]:
    let holder = Holder()
    let cursor = holder.values()
    holder.cursors.append(cursor)
    for value in cursor:
        print(value)
    return Ok(None)
""",
        capture_native_output=True,
    )

    assert result.returncode != 0
    assert result.stdout == "1\n"
    assert "generator pulled itself while running" in result.stderr


@E2E_SKIP
def test_abort_inside_a_generator_stops_the_program(tmp_path: Path) -> None:
    result = run_program(
        tmp_path,
        """fn picks(values: list[int32]) -> Iterator[int32]:
    for value in values:
        assert_ne(value, 8)
        yield value

fn main() -> Result[None, PipelineError]:
    for value in picks([7, 8, 9]):
        print(value)
    return Ok(None)
""",
        capture_native_output=True,
    )

    assert result.returncode == -6
    assert result.stdout == "7\n"
    assert result.stderr.startswith("assertion failed: assert_ne(value, 8)")


@E2E_SKIP
def test_generic_generators_over_lists_of_each_type(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """fn each[T](values: list[T]) -> Iterator[T]:
    for value in values:
        yield value

fn each_from[T](values: list[T]) -> Iterator[T]:
    yield from values

class Box[T]:
    items: list[T]

    fn new(items: list[T]):
        self.items = items

    fn walk(self) -> Iterator[T]:
        for item in self.items:
            yield item

fn main() -> Result[None, PipelineError]:
    for number in each([1, 2]):
        print(number)
    for word in each([`a{1}`, `b{2}`]):
        print(word)
    let inner: list[int32] = [3, 4]
    for values in each([inner, [5]]):
        print(values)
    for number in Box[int32]([6]).walk():
        print(number)
    for word in Box[string]([`c{3}`]).walk():
        print(word)
    print(inner)
    print(try to_list(each_from([7])))
    print(try to_list(each_from([`d{4}`])))
    return Ok(None)
""",
        "1\n2\na1\nb2\n[3, 4]\n[5]\n6\nc3\n[3, 4]\n[7]\n[d4]\n",
    )


@E2E_SKIP
def test_generator_dropped_during_its_own_pull_finishes_after_it(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """class Holder:
    it: Iterator[int32]

    fn new(it: Iterator[int32]):
        self.it = it

    fn values(self) -> Iterator[int32]:
        try:
            self.it := iter([5])
            yield 1
            yield 2
        finally:
            print('released')

fn main() -> Result[None, PipelineError]:
    let holder = Holder(iter([0]))
    holder.it := holder.values()
    let first: Option[int32] = try next(holder.it)
    print(first ?? -1)
    let second: Option[int32] = try next(holder.it)
    print(second ?? -1)
    return Ok(None)
""",
        "released\n1\n5\n",
    )


@E2E_SKIP
def test_pipeline_sources_returned_by_methods_are_released(tmp_path: Path) -> None:
    run_with_asan(
        tmp_path,
        """class Source:
    n: int32 = 1

    fn each(self) -> Iterator[string]:
        yield `a{self.n}`
        yield `b{self.n}`

    fn cursor(self) -> Iterator[int32]:
        return iter([self.n, 2])

    fn span(self) -> range[int32]:
        return 0..self.n

fn main() -> Result[None, PipelineError]:
    let source = Source()
    print(try to_list(source.each()))
    print(try source.each() |> take(1) |> to_list())
    print(try source.each() |> transform(lambda s: string -> string => `{s}!`) |> to_list())
    print(try to_list(source.cursor()))
    print(try to_list(iter(source.span())))
    let kept = source.each()
    print(try kept |> take(1) |> to_list())
    print(try to_list(kept))
    return Ok(None)
""",
        "[a1, b1]\n[a1]\n[a1!, b1!]\n[1, 2]\n[0]\n[a1]\n[b1]\n",
    )


@E2E_SKIP
@pytest.mark.parametrize(
    "source", ["= [7, 8, 9]", "= ![7, 8, 9]", "= {7, 8, 9}", ": tuple[int32, ...] = (7, 8, 9)", "= iter([7, 8, 9])"]
)
def test_a_generator_yields_the_index_of_a_loop(tmp_path: Path, source: str) -> None:
    run_with_asan(
        tmp_path,
        f"""fn places() -> Iterator[int64]:
    let items {source}
    for index, item in items:
        yield index
        yield index + int64(item)

fn main() -> Result[None, PipelineError]:
    let sum: int64 = 0
    for place in places():
        sum := sum * 3 + place
    print(sum)
    return Ok(None)
""",
        "692\n",
    )
