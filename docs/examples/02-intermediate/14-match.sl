# Match expression

fn classify(value: int32) -> string:
    # Literals, OR patterns, range patterns, binding, and guards.
    return match value:
        0 => 'zero'
        1 or 2 => 'one or two'
        3..=10 as n if n % 2 == 0 => 'even in [3, 10]'
        3..=10 as n => 'odd in [3, 10]'
        _ => 'other'

fn parse(text: string) -> Result[int32, string]:
    if text == '':
        return Err('empty')
    return Ok(int32(text))

# A `Result` needs no last `_` arm when `Ok` and `Err` both have one.
fn status(text: string) -> string:
    return match parse(text):
        Ok(0) => 'zero'
        Ok(_) => 'a number'
        Err(reason) => reason

# `true` and `false` cover a `bool`, also as a part of another value.
fn door(open: bool, locked: bool) -> string:
    return match (open, locked):
        (true, _) => 'open'
        (false, true) => 'locked'
        (false, false) => 'closed'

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

    print(status('0'))
    print(status('7'))
    print(status(''))

    print(door(true, false))
    print(door(false, false))

    # `_ as name` matches everything and names the value.
    print(match [3, 1, 2]:
        [] => 0
        [_, second] => second
        _ as all_values => all_values.get(0))
