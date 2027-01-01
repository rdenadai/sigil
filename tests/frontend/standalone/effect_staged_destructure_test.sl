effect Choice:
    fn first() -> int32:
        ...
    fn guard() -> bool:
        ...
fn choose() -> int32 & {Choice}:
    return perform Choice.first()
fn route(callback: Callable[int32] & {Choice}) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            for value in 1..3:
                match value:
                    number if perform Choice.guard() => print(number)
                    _ => print(0)
                let (left, right) = (value, value + 1)
                print(left + right)
            return resume 1
test 'destructured locals survive each suspended iteration':
    let result: int32 = handle route(choose):
        effect Choice.first() => resume 0
        effect Choice.guard():
            let a = resume true
            let b = resume false
            return a + b
    assert_eq(result, 4)
