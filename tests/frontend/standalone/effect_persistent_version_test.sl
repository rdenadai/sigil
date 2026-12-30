from std.data.collections import PersistentMap, PersistentSet, PersistentVector
effect Choose:
    fn next() -> int64:
        ...

fn path() -> list[int64] & {Choose}:
    let x = PersistentVector[int64]([0])
    x := x.append(perform Choose.next())
    x := x.append(perform Choose.next())
    x := x.set(0, 9)
    return x.to_list()

test 'a persistent vector advances separately in each branch':
    let paths: list[int64] = handle path():
        effect Choose.next():
            let first = resume 1
            let second = resume 2
            return [...first, ...second]
    let expected: list[int64] = [9, 1, 1, 9, 1, 2, 9, 2, 1, 9, 2, 2]
    assert_eq(paths, expected)
