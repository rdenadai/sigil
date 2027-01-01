import std.numbers.math as math

literal sized: int32 = math.abs($value)
literal text: list[int32] = to_list(transform(range($value), lambda x => x))
literal unknown: char = chr($value)
literal bare: int32 = 1
literal i: int32 = $value
literal twice: int32 = $value
literal twice: int32 = $value

fn main() -> None:
    let a = $value
    print(2text)
