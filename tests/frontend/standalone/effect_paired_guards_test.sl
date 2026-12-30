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
                [head, ...tail] if perform Choice.guard() and perform Choice.guard() => print(head)
                _ => print('fallback')
            return resume 1
test 'short circuit across two requests shares the selected list snapshot':
    let items: list[string] = ['selected']
    let result: int32 = handle route(choose, items):
        effect Choice.first() => resume 0
        effect Choice.guard():
            let first = resume true
            let second = resume false
            return first + second
    assert_eq(result, 3)
