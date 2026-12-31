effect Choice:
    fn pick(label: string) -> int32:
        ...

class Box:
    v: int32 = 3

    fn new(v: int32) -> Box:
        self.v := v
        return self

    fn plus(self) -> int32 & {Choice}:
        return self.v * 100 + perform Choice.pick('b')

fn apply(f: Callable[int32] & {Choice}) -> int32 & {Choice}:
    return f() * 10 + f()

fn swap(f: Callable[int32] & {Choice}, g: Callable[int32] & {Choice}) -> int32 & {Choice}:
    let x = f()
    (f, g) := (g, f)
    return x * 100 + f() * 10 + g()

fn build() -> int32 & {Choice}:
    fn one() -> int32 & {Choice}:
        return perform Choice.pick('a') + 1
    fn two() -> int32 & {Choice}:
        return perform Choice.pick('b') + 20
    let box = Box(2)
    let f: Callable[int32] & {Choice} = one
    let x = apply(f)
    f := box.plus
    let y = apply(f)
    f := two
    return x + y + apply(f) + swap(one, two)

fn main() -> None:
    let found: int32 = handle build():
        effect Choice.pick(label):
            let a: int32 = resume label == 'a' ? 1 : 2
            let b: int32 = resume label == 'a' ? 3 : 4
            return a + b
    print(found)
