# sum, min, max, some and every over collections, print with several values, input with a prompt, len of
# ranges and matrices, and the newer casts.
from std.data.collections import Deque, SortedSet

fn even(value: int32) -> bool:
    return value % 2 == 0

fn main() -> Result[None, PipelineError]:
    let numbers: list[int32] = [3, 1, 4, 1, 5]
    print('sum', sum(numbers), 'from', min(numbers), 'to', max(numbers))
    print(numbers |> some(even), every(numbers, even), every(numbers, lambda value => value > 0))

    let empty: list[int32] = []
    print(sum(empty), min(empty), some(empty, even), every(empty, even))

    let queue = Deque[int32](numbers)
    print(queue, SortedSet[string]({'b', 'a'}))
    # A std collection is read through its iterator, so the result is a Result.
    print(try to_list(reversed(queue)), try max(queue))

    let matrix: Matrix[int32] = m![[1, 2], [3, 4], [5, 6]]
    print(len(range(0, 10, 3)), len(matrix))

    print(int32(true), char(233), complex('1-2i'))

    let name = input('name? ')
    print(`hello {name}`)
    return Ok(None)
