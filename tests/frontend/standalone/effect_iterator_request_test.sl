effect Take:
    fn pick(value: int32) -> int32:
        ...

fn add(sum: int32, value: int32) -> int32 & {Take}:
    let selected = perform Take.pick(value)
    return sum + selected

test 'resuming reduce copies the accumulator but leaves the iterator advanced':
    let result = handle reduce(range(1, 3), 0, add):
        effect Take.pick(value):
            let first = resume value
            return resume value + 10
    assert_eq(result, Ok(11))

effect Read:
    fn vector(n: int32) -> Matrix[int32]:
        ...

fn work() -> Matrix[int32] & {Read}:
    let typed: Matrix[int32] = m![0, 0]
    for n in [1, 2]:
        typed += perform Read.vector(n)
    return typed + perform Read.vector(2)

test 'returning an immediate matrix binding preserves arithmetic evaluation':
    let value = handle work():
        effect Read.vector(n):
            let copy = resume m![n, n * 10]
            return copy
    assert_eq(value, m![5, 50])
