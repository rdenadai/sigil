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

fn relay() -> int32 & {Choice}:
    return other() + 1

fn apply(f: Callable[int32] & {Choice}) -> int32 & {Choice}:
    return f()

class Job:
    base: int32 = 0

    fn ask(self) -> int32 & {Choice}:
        return perform Choice.pick('b') + self.base

class Holder:
    job: Job = Job()

fn build() -> int32 & {Choice}:
    let zz: int32 = 0
    for zi in 0..2:
        zz += zi
    let q: int32 = handle other():
        effect Choice.pick(x):
            let a: int32 = resume 7
            return a + 1
    return perform Choice.pick('a') * 10 + q

fn main() -> None:
    let found: int32 = handle build():
        effect Choice.pick(label):
            print(label)
            if label == 'b':
                return abort -1
            return resume label == 'a' ? 1 : 2
        effect Choice.num(label):
            let a: int32 = resume label == 'a' ? 2.5 : 4.0
            print(`after {label}`)
            return a + 1000
        effect Choice.name(label) => resume label == 'a' ? 'xx' : 'yyy'
        effect Choice.items(label) => resume label == 'a' ? [1, 2] : [3]
    print(found)
