effect Choice:
    fn first() -> int32:
        ...
    fn guard() -> bool:
        ...

fn choose() -> int32 & {Choice}:
    return perform Choice.first()

fn route(callback: Callable[int32] & {Choice}, items: list[string]) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            match items:
                [head, ...tail] if perform Choice.guard() => print(head)
                _ => print('first fallback')
            match items:
                [head, ...tail] if perform Choice.guard() => print(len(tail))
                _ => print('second fallback')
            return resume 1

test 'each resumed guard dispatches the following guard independently':
    let items: list[string] = ['one', 'two']
    let result: int32 = handle route(choose, items):
        effect Choice.first() => resume 0
        effect Choice.guard():
            let first = resume true
            let second = resume false
            return first + second
    assert_eq(result, 4)
