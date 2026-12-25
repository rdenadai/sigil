# A wrong position is a mistake in the program. A missing key is an answer.

from std.data.collections import PersistentMap, PersistentVector

fn main() -> None:
    # By key: `None`, or a fallback
    let stock = {'pen': 3}
    print(stock.get('pen'))
    print(stock.get('ink'))
    print(stock.get('ink', 0))
    print(stock.remove('ink'))

    # By position: `get(5)` stops the program, and a fallback says that nothing there is fine.
    let row = [10, 20]
    print(row.get(1))
    print(row.get(5, 0))
    print(row.get(-1, 0))

    # The neighbors of each number, with 0 outside of the row
    for index in 0..2:
        print(row.get(index - 1, 0) + row.get(index + 1, 0))

    # By value: whether it was there
    let seen = {'a', 'b'}
    print(seen.remove('a'))
    print(seen.remove('z'))

    # From an end: `None` when nothing is left
    let last: list[int32] = [7]
    print(last.pop())
    print(last.pop())

    # The collections that never change follow the same rule.
    print(PersistentMap({'pen': 3}).get('ink'))
    print(PersistentVector([1, 2]).get(2, 0))
