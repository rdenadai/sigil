effect Choice:
    fn pick(label: string) -> int32:
        ...

class Box:
    v: int32 = 3

    fn new(v: int32) -> Box:
        self.v := v
        return self

    fn plus(self, n: int32) -> int32 & {Choice}:
        return self.v * 100 + n + perform Choice.pick('b')

fn apply(f: Callable[int32] & {Choice}) -> int32 & {Choice}:
    return ask() * 10 + f()
fn ask() -> int32 & {Choice}:
    return perform Choice.pick('a')

fn build() -> int32 & {Choice}:
    let box: Box = Box(1)
    let f: Callable[int32, int32] & {Choice} = box.plus
    let first: int32 = f(2)
    box.v := 5
    return first * 10 + f(ask())

fn main() -> None:
    let found: int32 = handle build():
        effect Choice.pick(label):
            let a: int32 = resume label == 'a' ? 1 : 2
            let b: int32 = resume label == 'a' ? 3 : 4
            return a * 3 + b
    print(found)
