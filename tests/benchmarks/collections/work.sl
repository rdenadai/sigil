import std.system.env as env

extern 'C' fn allocation_calls() -> int64

record Pair:
    x: int64
    y: int64

class Base:
    fn read(self) -> int64:
        return 1

class Extra:
    n: int32 = 0

class Both(Base, Extra):
    override fn read(self) -> int64:
        return 2

fn dispatch(item: Base, n: int32) -> int64:
    let total: int64 = 0
    for i in 0..n:
        total += item.read()
    return total

fn main() -> None:
    let args = env.args()
    let mode = args.get(0)
    let n = int32(args.get(1))
    if mode == 'bytes':
        let data: list[byte] = []
        let b = byte(7)
        for i in 0..n:
            data.append(b)
        print(data.len())
        print(int32(data.get(n - 1)))
    if mode == 'ints':
        let numbers: list[int64] = []
        for i in 0..n:
            numbers.append(int64(i))
        print(numbers.len())
        print(numbers.get(n - 1))
    if mode == 'map':
        let values: map[int64, string] = {}
        let start: int64 = 0
        unsafe:
            start := allocation_calls()
        for i in 0..n:
            values.set(int64(i), 'hello')
        unsafe:
            print(allocation_calls() - start)
        print(values.len())
        print(values.get(int64(n - 1), 'missing'))
    if mode == 'records':
        let items: list[Pair] = []
        for i in 0..1024:
            items.append(Pair { x: int64(i), y: 1 })
        let total: int64 = 0
        for i in 0..n:
            for pair in items:
                total += pair.x + pair.y
        print(total)
    if mode == 'indexed':
        print(dispatch(Base(), n))
    if mode == 'named':
        print(dispatch(Both(), n))
