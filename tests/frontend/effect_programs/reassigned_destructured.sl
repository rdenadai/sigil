effect Choice:
    fn pick(label: string) -> int32:
        ...

fn build() -> int32 & {Choice}:
    fn one() -> int32 & {Choice}:
        return perform Choice.pick('a') + 1
    fn two() -> int32 & {Choice}:
        return perform Choice.pick('b') + 20

    let f: Callable[int32] & {Choice} = one
    let g: Callable[int32] & {Choice} = two
    let x = f()
    (f, g) := (g, f)
    return x * 100 + f() * 10 + g()

fn main() -> None:
    let found: int32 = handle build():
        effect Choice.pick(label):
            let a: int32 = resume label == 'a' ? 1 : 2
            let b: int32 = resume label == 'a' ? 3 : 4
            return a + b
    print(found)
