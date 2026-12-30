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

class Job:
    base: int32 = 0

    fn build(self) -> int32 & {Choice}:
        let p: int32 = perform Choice.pick('a')
        let q: int32 = perform Choice.pick('b')
        let r: int32 = other()
        return p * 100 + q * 10 + r

fn main() -> None:
    let found: int32 = handle Job().build():
        effect Choice.pick(label):
            let a: int32 = resume label == 'a' ? 1 : 2
            let b: int32 = resume label == 'a' ? 3 : 4
            return a * 100 + b
        effect Choice.num(label) => resume label == 'a' ? 2.5 : 4.0
        effect Choice.name(label) => resume label == 'a' ? 'xx' : 'yyy'
        effect Choice.items(label) => resume label == 'a' ? [1, 2] : [3]
    print(found)
