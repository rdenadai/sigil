effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...

fn choose() -> int32 & {Choice}:
    let first: int32 = perform Choice.first()
    return first + perform Choice.second()

fn route(callback: Callable[int32] & {Choice}) -> int32 & {Choice}:
    let count: int32 = 0
    let result: int32 = handle callback():
        effect Choice.first():
            loop count < 2:
                if count == 0:
                    resume count
                count := count + 1
            return count
    print(count)
    return result

test 'resume updates the shared counter before exposing the result':
    let result: int32 = handle route(choose):
        effect Choice.first() => resume 0
        effect Choice.second():
            let first: int32 = resume 1
            let second: int32 = resume 2
            return first + second
    assert_eq(result, 4)
