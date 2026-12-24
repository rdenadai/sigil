# `sigil check --verify` proves this file too. Of a string the solver knows the length, and whether two are equal.

type Name = string where 0 < value.len() <= 20

record User:
    name: Name
    city: string = 'unknown'

# The type of a field is a fact, so the divisor is never 0.
pure fn share(user: User, points: int64) -> int64:
    return points // user.name.len()

# A string of the source is known completely.
pure fn code(answer: string) -> int32:
    ensures (answer == 'yes') == (result == 1)
    ensures result != 2 or answer.len() == 2
    return match answer:
        'yes' => 1
        'no' => 2
        _ => 0

pure fn find(names: list[string], wanted: string) -> int64:
    ensures -1 <= result < names.len()
    ensures result == -1 or names.get(result) == wanted
    for index, name in names:
        if name == wanted:
            return index
    return -1

# Only the empty string has the length 0. The conversion to `Name` cannot stop the program after the first test.
pure fn named(text: string) -> User:
    ensures result.name == text or text == '' or text.len() > 20
    if text.len() == 0 or text.len() > 20:
        return User { name: 'nobody' }
    return User { name: Name(text), city: 'Lisbon' }

fn main() -> None:
    print(share(named('Ana'), 90))
    print(code('no'))
    print(find(['a', 'b'], 'b'))
    print(named(''))
