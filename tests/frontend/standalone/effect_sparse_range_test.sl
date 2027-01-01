effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    let first: int32 = perform Choice.pick()
    let total: int32 = 0
    for item in 0..200000:
        if item == 3:
            total := total + perform Choice.pick()
        else:
            total := total + 1
    return total + first

test 'sparse ranges keep the prefix once per resume':
    let result: int32 = handle choose():
        effect Choice.pick():
            let first: int32 = resume 1
            let second: int32 = resume 2
            return first + second
    assert_eq(result, 800008)
