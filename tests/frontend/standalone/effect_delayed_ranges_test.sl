effect Choice:
    fn pick() -> int32:
        ...
    fn other(value: int32) -> int32:
        ...

fn choose(count: int32) -> int32 & {Choice}:
    let total: int32 = 0
    for item in 0..count:
        total := total + perform Choice.pick()
    return total

fn route(count: int32) -> int32 & {Choice}:
    let runs: int32 = 0
    let result: int32 = handle choose(count):
        effect Choice.pick():
            try:
                let a: int32 = resume 1
                let b: int32 = perform Choice.other(a)
                return b + 1
            finally:
                runs := runs + 1
    assert_eq(runs, count)
    return result

test 'each resumed counter observes completed suffixes only':
    let result: int32 = handle route(3):
        effect Choice.other(value):
            let left: int32 = resume value
            let right: int32 = resume value + 1
            return left + right
        effect Choice.pick() => resume 1
    assert_eq(result, 60)
