# The escapes of a quoted string work in a template and beside its interpolations (#883).
const GREETING = `caf\u{e9}`

fn positive(x: int32) -> int32:
    requires x > 0, 'x is \u{3e} 0'
    return x

fn main() -> None:
    let n: int32 = 2
    print(`a\u{41}`)
    print(`\u{41}\u{e9}\u{1F600}`)
    print(`{n}\u{41}{n}\u{42}`)
    print(`\u{7b}n\u{7d}`)
    print(`\\u{n}`)
    print(`\{\u{41}\}`)
    print(`tab\t\'\"\\`)
    print(len(`a\u{0}b`))
    print(GREETING)
    let mark: char = c'\"'
    print(mark)
    print(c'\u{41}')
    print(c'\\')
    assert positive(1) == 1, 'one \u{3d} one'
