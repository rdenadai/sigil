
effect Pick:
    fn pick(limit: int32) -> int32:
        ...

fn total(values: list[int32], fixed: array[int64, 2]) -> int32 & {Pick}:
    let sum = 0
    for value in values:
        let chosen = perform Pick.pick(value)
        values.set(0, values.get(0) + chosen)
        fixed.set(1, fixed.get(1) + int64(chosen))
        sum += chosen * value + values.get(0)
    for value in fixed:
        sum += perform Pick.pick(int32(value))
    return sum

test 'resumed folds keep independent cursors and share mutated collection items':
    let values: list[int32] = [1, 2]
    let fixed: array[int64, 2] = ![1, 2]
    let result = handle total(values, fixed):
        effect Pick.pick(limit):
            let first = resume limit
            let second = resume 1
            return first + second
    assert_eq(result, 316)
    assert_eq(values.get(0), 9)
    assert_eq(fixed.get(1), 10)
