class Rank:
    n: int32

    fn new(n: int32):
        self.n = n

    pub fn compare(self, other: Rank) -> int32:
        return self.n.compare(other.n)

    pub fn to_string(self) -> string:
        return `rank {self.n}`

fn positive(value: int32) -> bool:
    return value > 0

fn letters() -> Iterator[string]:
    yield 'b'
    yield 'a'

pure fn total(values: list[int32]) -> int32:
    return sum(values) + (min(values) ?? 0)

pure fn ordered(values: list[int32]) -> bool:
    return every(values, lambda value => value > 0) and some(values, lambda value => value > 1)

fn largest[T: Comparable](values: list[T]) -> Option[T]:
    return max(values)

fn run() -> Result[None, PipelineError]:
    let numbers: list[int32] = [3, 1, 2]
    print(sum(numbers), numbers |> sum, min(numbers), numbers |> max)
    print(sum({1, 2}), sum(![byte(200), byte(100)]), sum(range(5)), min(0..=3))
    let many: tuple[int32, ...] = (4, 2, 8)
    print(sum(many), min(many), max(many), sum([1.5, 2.0]))
    let empty: list[int32] = []
    print(sum(empty), min(empty), max(empty), some(empty, positive), every(empty, positive))
    let nothing: list[float64] = []
    print(sum(nothing))
    print(min([Rank(3), Rank(1)]), max(['x', 'y']), min([(2, 'b'), (1, 'z')]))
    print(min(3, 7), max(3, 7), max(...(1, 2)), min(...([5, 3],)))
    print(some([false, true]), every([true, false]), some([1, -1], positive), [1, 2] |> every(positive))
    let limit = 2
    print(numbers |> some(lambda value => value > limit), every(numbers, lambda value => value > limit))
    print(try sum(iter([1.5, 2.0])), try min(letters()), try iter([4, 9]) |> max)
    let stream = iter([1, 2, 3, 4])
    # The items after the one that decided stay in the iterator.
    print(try some(stream, lambda value => value == 2), try sum(stream))
    print(total(numbers), ordered(numbers), largest([1, 5, 2]), largest(['b', 'a']))
    return Ok(None)

fn main() -> None:
    match run():
        Ok(_) => print('done')
        Err(problem) => print(problem.code)
