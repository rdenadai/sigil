effect Choice:
    fn first() -> int32:
        ...
    fn second(value: int32) -> int32:
        ...

fn choose() -> int32 & {Choice}:
    let first: int32 = perform Choice.first()
    return perform Choice.second(first)

fn route(callback: Callable[int32] & {Choice}, values: list[int32]) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            for value in values:
                resume value
            return 9

test 'each outer resume visits the remaining collection with the same payload':
    let values: list[int32] = [1, 2]
    let result: int32 = handle route(choose, values):
        effect Choice.first() => resume 0
        effect Choice.second(value):
            print(value)
            let first: int32 = resume value
            let second: int32 = resume value
            return first + second
    assert_eq(result, 36)
