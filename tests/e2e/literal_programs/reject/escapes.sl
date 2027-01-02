# Each of these passed `check` and stopped `run` without a place (#883).
fn required(x: int32) -> int32:
    requires x > 0, 'q\qz'
    return x

fn main() -> None:
    let n: int32 = 1
    print(`q\qz`)
    print(`{n} \x41`)
    print(`\u41`)
    print(`\u{D800}`)
    print(`\u{}`)
    print(`\u{41`)
    print(`\u{{n}`)
    print(c'\a')
    print(c'\u0041')
    print(c'\101')
    print(c'\N{BULLET}')
    print(c'\u{ 41 }')
    print(c'ab')
    assert required(n) == 1, 'q\qz'
