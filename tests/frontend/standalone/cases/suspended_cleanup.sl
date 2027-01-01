effect Choice:
    fn pick() -> int32:
        ...

fn choose(text: string) -> int32 & {Choice}:
    let saved = 'before'
    try:
        return perform Choice.pick()
    finally:
        saved := text
        print(saved)

fn main() -> None:
    let result: int32 = handle choose('saved'):
        effect Choice.pick():
            let first = resume 4
            let second = resume 5
            return first + second
    print(result)
