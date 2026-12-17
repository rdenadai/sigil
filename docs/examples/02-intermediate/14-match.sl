# Match expression

fn classify(value: int32) -> string:
    # Literals, OR patterns, range patterns, binding, and guards.
    return match value:
        0 => 'zero'
        1 or 2 => 'one or two'
        3..=10 as n if n % 2 == 0 => 'even in [3, 10]'
        3..=10 as n => 'odd in [3, 10]'
        _ => 'other'

fn main() -> None:
    print(classify(2))
    print(classify(4))
    print(classify(5))
    print(classify(11))

    # `match` is an expression and can initialize a binding.
    let label: string = match classify(4):
        'even in [3, 10]' => 'matched even'
        _ => 'no match'

    # Pattern destructuring of a tuple.
    let pair: tuple[int32, int32] = (1, 2)
    let sum: int32 = match pair:
        (1, b) => 1 + b
        _ => 0

    print(label)
    print(sum)
