# `sigil check --verify` proves this file too. A read at an index stops a program when the index is not in the list,
# so each `get` needs a proof that it is.

type Percent = int32 where 0 <= value <= 100

record Report:
    lowest: Percent
    highest: Percent
    invariant lowest <= highest

# The solver knows the elements of `marks` only by their type and by what the loop says of them.
pure fn report(marks: list[Percent]) -> Report:
    requires marks.len() > 0
    ensures result.lowest <= marks.get(0) <= result.highest
    let low = marks.get(0)
    let high = low
    for mark in marks:
        invariant low <= marks.get(0) <= high
        if mark < low:
            low := mark
        if mark > high:
            high := mark
    # The invariant of the record is one more thing to prove.
    return Report { lowest: low, highest: high }

# A `return` in a loop knows the test that led to it.
pure fn find(items: list[int32], wanted: int32) -> int64:
    ensures -1 <= result < items.len()
    ensures result == -1 or items.get(result) == wanted
    for index, item in items:
        if item == wanted:
            return index
    return -1

# A function can fill a list that it makes itself.
pure fn doubled(items: list[int8]) -> list[int32]:
    ensures result.len() == items.len()
    let made: list[int32] = []
    for index in 0..items.len():
        invariant made.len() == index
        made.append(int32(items.get(index)) * 2)
    return made

# Two names of one array: the change through `same` is one of `values`.
pure fn swapped(values: array[int32, 2]) -> array[int32, 2]:
    ensures result == ![values.get(1), values.get(0)]
    let made = ![0, 0]
    let same = made
    same.set(0, values.get(1))
    same.set(1, values.get(0))
    return made

fn main() -> None:
    let found = report([60, 95, 12])
    print(`{found.lowest} to {found.highest}`)
    print(find([4, 8, 15], 8))
    print(find([4, 8, 15], 9))
    print(doubled([1, 100]))
    print(swapped(![3, 4]))
