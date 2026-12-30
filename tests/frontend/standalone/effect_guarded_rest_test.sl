effect Choice:
    fn first() -> int32:
        ...
    fn guard() -> bool:
        ...
    fn next() -> int32:
        ...
fn choose() -> int32 & {Choice}:
    return perform Choice.first()
fn noop() -> None:
    return None
fn route(callback: Callable[int32] & {Choice}, a: string, b: string) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            for value in 1..2:
                match value:
                    number if perform Choice.guard() => noop()
                    _ => noop()
                const (head, ...tail) = (a, b, value)
                perform Choice.next()
                const (word, count) = tail
                assert_eq(head, 'hello')
                assert_eq(word, 'world')
            return resume 1

test 'rest bindings keep the original tuple on repeated resumption':
    let a: string = 'hello'
    let b: string = 'world'
    let result: int32 = handle route(choose, a, b):
        effect Choice.first() => resume 0
        effect Choice.guard() => resume true
        effect Choice.next():
            let a = resume 0
            let b = resume 0
            return a + b
    assert_eq(result, 2)
