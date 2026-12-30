effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...
    fn third() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    let first: int32 = perform Choice.first()
    let second: int32 = perform Choice.second()
    let third: int32 = perform Choice.third()
    return first + second + third

fn inner(callback: Callable[int32] & {Choice}) -> int32 & {Choice}:
    let inner_seen: int32 = 0
    let result: int32 = handle callback():
        effect Choice.first():
            try:
                return resume 1
            finally:
                inner_seen := inner_seen + 1
    print(inner_seen)
    return result

fn outer(callback: Callable[int32] & {Choice}) -> int32 & {Choice}:
    let outer_seen: int32 = 0
    let result: int32 = handle inner(callback):
        effect Choice.second():
            try:
                return resume 2
            finally:
                outer_seen := outer_seen + 1
    print(outer_seen)
    return result

test 'nested handlers keep distinct shared counter slots':
    let result: int32 = handle outer(choose):
        effect Choice.first() => resume 0
        effect Choice.second() => resume 0
        effect Choice.third():
            let first: int32 = resume 3
            let second: int32 = resume 4
            return first + second
    assert_eq(result, 13)
