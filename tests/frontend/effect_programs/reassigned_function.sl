effect Choice:
    fn pick(label: string) -> int32:
        ...

fn named() -> int32 & {Choice}:
    return perform Choice.pick('a') + 7

fn build() -> int32 & {Choice}:
    let k: int32 = 1
    fn first() -> int32 & {Choice}:
        return perform Choice.pick('a') + k
    fn second() -> int32 & {Choice}:
        return perform Choice.pick('b') + 20
    let f: Callable[int32] & {Choice} = first
    let g: Callable[int32] & {Choice} = second
    let total: int32 = 0
    for i in 0..2:
        total := total * 3 + f()
        if i == 0:
            f := g
    f := named
    return total + f()

fn main() -> None:
    let found: int32 = handle build():
        effect Choice.pick(label):
            let a: int32 = resume label == 'a' ? 1 : 2
            let b: int32 = resume label == 'a' ? 3 : 4
            return a + b
    print(found)
