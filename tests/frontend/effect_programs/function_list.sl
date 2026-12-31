effect Choice:
    fn pick(label: string) -> int32:
        ...

fn ask() -> int32 & {Choice}:
    return perform Choice.pick('a')

fn other() -> int32 & {Choice}:
    return perform Choice.pick('b')

class Box:
    v: int32 = 3

    fn new(v: int32) -> Box:
        self.v := v
        return self

    fn plus(self) -> int32 & {Choice}:
        return self.v * 100 + perform Choice.pick('b')

fn build() -> int32 & {Choice}:
    let fs: list[Callable[int32] & {Choice}] = [ask, other]
    let first: Callable[int32] & {Choice} = fs.get(0)
    let second: Callable[int32] & {Choice} = fs.get(1)
    return first() * 10 + second()

fn main() -> None:
    let found: int32 = handle build():
        effect Choice.pick(label):
            let a: int32 = resume label == 'a' ? 1 : 2
            let b: int32 = resume label == 'a' ? 3 : 4
            return a * 100 + b
    print(found)
