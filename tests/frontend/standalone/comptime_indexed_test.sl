fn changed() -> int64:
    let values: list[int64] = [2, 4]
    values.set(0, 3)
    values.insert(1, 6)
    let middle = values.remove(1)
    let pair: array[int64, 2] = ![1, 2]
    pair.set(1, values.get(0) + middle)
    return pair.get(1) + values.get(9, 5)

test 'comptime indexed writes and fallback reads agree with runtime':
    const result = comptime changed()
    assert result == 14
    assert result == changed()

fn next_multiple(start: int32) -> int32:
    let n = start
    loop:
        let previous = n++
        if previous % 7 == 0:
            return n

test 'comptime postfix updates return the previous value':
    const result = comptime next_multiple(3)
    assert result == 8
    assert result == next_multiple(3)
