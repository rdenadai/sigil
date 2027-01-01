literal k: int32 = $value * 1000
literal name: string = `item {$value}`

const LIMIT: int32 = 5k
const LATER: int32 = comptime 2k + 1

fn pick(size: int32 = 3k) -> int32:
    return size

fn describe(n: int32) -> string:
    return match n:
        5k => 'five'
        -5k => 'minus five'
        1k or 2k => 'small'
        _ => 'other'

fn present(n: Option[int32]) -> string:
    return match n:
        1k => 'one'
        None => 'none'
        _ => 'other'

fn main() -> None:
    print(LIMIT)
    print(LATER)
    print(pick())
    print(comptime 4k)
    let items = [10, 20, 30]
    print(items.get(0k))
    let count = 0
    for i in 0k..1k:
        count := count + 1
    print(count)
    print(sum(range(2k)))
    let table = {1k: 'a'}
    print(table.get(1000, 'missing'))
    print(describe(5000))
    print(describe(-5000))
    print(describe(2000))
    print(describe(3))
    print(present(1000))
    print(present(None))
    print(match 'item 3':
        3name => 'matched'
        _ => 'no')
