effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    let first: int32 = perform Choice.first()
    return first + perform Choice.second()

fn route(callback: Callable[int32] & {Choice}) -> int32 & {Choice}:
    return handle callback():
        effect Choice.first():
            let count: int32 = 0
            for value in 0..1:
                if value == 0:
                    resume value
                if true:
                    count := count + 2
                else:
                    count := count + 3
                print(count)
            return count

test 'the resumed loop writes to each independent state':
    let result: int32 = handle route(choose):
        effect Choice.first() => resume 0
        effect Choice.second():
            let first: int32 = resume 1
            let second: int32 = resume 2
            return first + second
    assert_eq(result, 4)
