effect Choice:
    fn pick() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    return perform Choice.pick() + 10

fn apply(callback: Callable[int32] & {Choice}) -> int32 & {Choice}:
    print(1)
    return callback()

fn factory(callback: Callable[int32] & {Choice}) -> (Callable[int32] & {Choice}):
    let alias: Callable[int32] & {Choice} = callback
    alias := choose
    return alias

test 'each answer returns through the complete callback':
    let operation: Callable[int32] & {Choice} = factory(choose)
    let result: int32 = handle apply(operation):
        effect Choice.pick():
            let first: int32 = resume 1
            let second: int32 = resume 2
            return first + second
    assert_eq(result, 23)
