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

fn build() -> int32 & {Choice}:
    fn one() -> int32 & {Choice}:
        return perform Choice.pick('a') + 1
    fn two() -> int32 & {Choice}:
        return perform Choice.pick('b') + 20

    let box = Box(2)
    let f: Callable[int32] & {Choice} = one
    let x = f()
    f := box.plus
    box := Box(9)
    return x * 1000 + f()

fn main() -> None:
    let found: int32 = handle build():
        effect Choice.pick(label):
            let a: int32 = resume label == 'a' ? 1 : 2
            let b: int32 = resume label == 'a' ? 3 : 4
            return a + b
    print(found)
