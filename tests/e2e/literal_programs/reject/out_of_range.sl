literal tiny: int8 = $value
literal octet: byte = $value
literal plain: int32 = $value
literal wide: int64 = $value

record Small:
    v: int8

literal small: Small = Small { v: $value }

fn main() -> None:
    let a = 300tiny
    let b = -129tiny
    let c = 256octet
    let d = -1octet
    let e = 5_000_000_000plain
    let f = 9_223_372_036_854_775_808wide
    let g = 300small
