effect Choice:
    fn first() -> int32:
        ...
    fn second() -> int32:
        ...

fn choose(label: string) -> int32 & {Choice}:
    let value: int32 = perform Choice.first()
    print(label)
    print(value)
    return value

fn route(flags: list[bool], label: string) -> int32 & {Choice}:
    return handle choose(label):
        effect Choice.first():
            for flag in flags:
                if flag:
                    let value: int32 = perform Choice.second()
                    resume value
            return 9

test 'a captured string stays live during repeated continuation calls':
    let flags: list[bool] = [true, true]
    let label: string = 'retained'
    let result: int32 = handle route(flags, label):
        effect Choice.first() => resume 0
        effect Choice.second():
            let first: int32 = resume 1
            let second: int32 = resume 2
            return first + second
    assert_eq(result, 36)
    print(label)
