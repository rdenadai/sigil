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
    let g: Callable[int32, int32] & {Choice} = box.plus
    box := Box(7)
    let k: int32 = 1
    fn down(n: int32) -> int32 & {Choice}:
        if n == 0:
            return k
        return perform Choice.pick('b') + down(n - 1)
    fn add() -> int32 & {Choice}:
        return down(1) + k
    let h: Callable[int32] & {Choice} = add
    return apply(add) * 1000 + g(5) + h() + apply(h)

fn main() -> None:
    let found: int32 = handle build():
        effect Choice.pick(label):
            let a: int32 = resume label == 'a' ? 1 : 2
            return a
    print(found)
