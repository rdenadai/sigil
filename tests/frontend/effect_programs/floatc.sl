effect Choice:
    fn pick(label: string) -> int32:
        ...
    fn num(label: string) -> float64:
        ...
    fn name(label: string) -> string:
        ...
    fn items(label: string) -> list[int32]:
        ...

fn ask() -> int32 & {Choice}:
    return perform Choice.pick('a')

fn other() -> int32 & {Choice}:
    return perform Choice.pick('b')

fn askf() -> float64 & {Choice}:
    return perform Choice.num('a')

fn otherf() -> float64 & {Choice}:
    return perform Choice.num('b')

fn asks() -> string & {Choice}:
    return perform Choice.name('a')

fn others() -> string & {Choice}:
    return perform Choice.name('b')

fn askl() -> list[int32] & {Choice}:
    return perform Choice.items('a')

fn otherl() -> list[int32] & {Choice}:
    return perform Choice.items('b')

fn two(x: int32, y: int32) -> int32:
    return x * 10 + y

fn inc(x: int32) -> int32:
    return x + 1

class Box:
    v: int32 = 3

    fn new(v: int32) -> Box:
        self.v := v
        return self

    fn plus(self, x: int32) -> int32:
        return self.v * 100 + x

    fn both(self, x: int32, y: int32) -> int32:
        return self.v * 100 + x * 10 + y

record Pair:
    x: int32
    y: int32

fn build() -> float64 & {Choice}:
    for zi in 0..1:
        print(zi)
    return float64(perform Choice.pick('a')) + float64(other()) / 8.0

fn main() -> None:
    let found: float64 = handle build():
        effect Choice.pick(label):
            let a: float64 = resume label == 'a' ? 1 : 2
            let b: float64 = resume label == 'a' ? 3 : 4
            return a * 100.0 + b
        effect Choice.num(label) => resume 1.0
        effect Choice.name(label) => resume 'x'
        effect Choice.items(label) => resume [1]
    print(found)
