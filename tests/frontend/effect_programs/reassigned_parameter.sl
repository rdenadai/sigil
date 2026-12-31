effect Choice:
    fn pick(label: string) -> int32:
        ...

fn apply(f: Callable[int32, int32] & {Choice}, g: Callable[int32, int32] & {Choice}, n: int32) -> int32 & {Choice}:
    let x: int32 = f(n)
    if n > 1:
        f := g
    return x * 100 + f(x)

fn build() -> int32 & {Choice}:
    let k: int32 = 1
    fn first(v: int32) -> int32 & {Choice}:
        return perform Choice.pick('a') + k + v
    fn second(v: int32) -> int32 & {Choice}:
        return perform Choice.pick('b') + 20 + v
    return apply(first, second, 1) + apply(second, first, 2)

fn main() -> None:
    let found: int32 = handle build():
        effect Choice.pick(label):
            let a: int32 = resume label == 'a' ? 1 : 2
            let b: int32 = resume label == 'a' ? 3 : 4
            return a + b
    print(found)
