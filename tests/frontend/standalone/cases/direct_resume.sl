effect Choice:
    fn pick() -> int64:
        ...

fn main():
    let value: int32 = -2147483647
    let result: int64 = handle perform Choice.pick():
        effect Choice.pick():
            let first: int64 = resume value
            let second: int64 = resume value
            return first + second
    print(result)
