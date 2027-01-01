effect Choice:
    fn first() -> int32:
        ...
    fn next() -> int32:
        ...
    fn second() -> int32:
        ...
fn choose() -> int32 & {Choice}:
    return perform Choice.first()
fn next_value() -> int32 & {Choice}:
    return perform Choice.next()
fn second_value() -> int32 & {Choice}:
    return perform Choice.second()
fn route(callback: Callable[int32] & {Choice}) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            try:
                let first = perform Choice.next()
                let second = second_value()
                print(first)
                print(second)
            finally:
                print('cleanup')
            print('after')
            return resume 1
test 'discarded try clauses run cleanup independently':
    let result: int32 = handle route(choose):
        effect Choice.first() => resume 0
        effect Choice.next() => resume 2
        effect Choice.second():
            resume 3
            return resume 4
    assert_eq(result, 1)
