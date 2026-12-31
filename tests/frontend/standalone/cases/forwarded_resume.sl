effect Choice:
    fn pick() -> int32:
        ...

fn choose(base: int32) -> int32 & {Choice}:
    print('saved')
    return base + perform Choice.pick()

fn forward(base: int32) -> int32 & {Choice}:
    return choose(base) + 1

fn main():
    let result: int32 = handle forward(10):
        effect Choice.pick():
            let first: int32 = resume 1
            let second: int32 = resume 2
            return first + second
    print(result)
