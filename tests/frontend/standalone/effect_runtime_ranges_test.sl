effect Collect:
    fn next() -> int32:
        ...

fn sum_values(count: int32) -> int32 & {Collect}:
    let sum: int32 = 0
    for item in 0..count:
        sum := sum + perform Collect.next()
    return sum

fn branch_sum(count: int32) -> int32:
    let result = handle sum_values(count):
        effect Collect.next():
            let a = resume 1
            let b = resume 2
            return a + b
    return result

test 'runtime ranges suspend only when they contain elements':
    assert_eq(branch_sum(0), 0)
    assert_eq(branch_sum(1), 3)
    assert_eq(branch_sum(3), 36)
    assert_eq(branch_sum(-2), 12)

fn work(tag: string) -> Result[int32, string] & {Collect}:
    try:
        let first: int32 = perform Collect.next()
        return Ok(first + perform Collect.next())
    finally:
        try:
            let value: int32 = try Err(tag)
            print(value)
        catch error:
            print(error)

test 'a final result expression resumes with earlier answers and nested cleanup':
    let result = handle work('closed'):
        effect Collect.next():
            resume 1
            return resume 2
    assert_eq(result, Ok(4))
