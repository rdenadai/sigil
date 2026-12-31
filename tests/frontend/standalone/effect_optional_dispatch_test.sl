effect Choice:
    fn first() -> int32:
        ...
    fn pick() -> int32:
        ...
    fn fallback() -> int32:
        ...
class Box:
    pub fn add(self, value: int32) -> int32:
        return value + 10
fn choose() -> int32 & {Choice}:
    return perform Choice.first()
fn route(callback: Callable[int32] & {Choice}, box: Option[Box]) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            match 1:
                1 if (box?.add(perform Choice.pick()) ?? perform Choice.fallback()) > 10 => print(7)
                _ => print(8)
            return resume 1
test 'the present branch dispatches only its argument handler':
    let result: int32 = handle route(choose, Box()):
        effect Choice.first() => resume 0
        effect Choice.pick():
            let a = resume 1
            let b = resume 0
            return a + b
        effect Choice.fallback():
            let a = resume 1
            let b = resume 0
            return a + b + 10
    assert_eq(result, 2)
test 'the absent branch dispatches only its fallback handler':
    let result: int32 = handle route(choose, None):
        effect Choice.first() => resume 0
        effect Choice.pick():
            let a = resume 11
            let b = resume 0
            return a + b + 10
        effect Choice.fallback():
            let a = resume 11
            let b = resume 0
            return a + b
    assert_eq(result, 2)
