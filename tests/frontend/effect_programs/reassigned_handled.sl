effect Choice:
    fn pick(label: string) -> int32:
        ...

fn main() -> None:
    let k: int32 = 4
    fn one() -> int32 & {Choice}:
        return perform Choice.pick('a') + k
    fn two() -> int32 & {Choice}:
        return perform Choice.pick('b') + 20
    let f: Callable[int32] & {Choice} = one
    f := two
    let found: int32 = handle f():
        effect Choice.pick(label):
            let a: int32 = resume label == 'a' ? 1 : 2
            let b: int32 = resume label == 'a' ? 3 : 4
            return a + b
    print(found)
