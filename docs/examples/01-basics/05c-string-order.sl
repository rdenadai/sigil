# Order of strings and characters
# `<`, `<=`, `>`, `>=`, min, max, and list.sort use one order: the Unicode code points,
# from the first character on. A string comes after each of its own beginnings.

fn is_digit(letter: char) -> bool:
    return c'0' <= letter <= c'9'

fn first(names: list[string]) -> string:
    let found = names.get(0)
    for name in names:
        found := min(found, name)
    return found

fn main() -> None:
    print('ana' < 'bia')
    print('ana' < 'anabela')
    print('10' < '9')
    # Capital letters come before small ones, and letters with accents after 'z'.
    print('Zoe' < 'ana' < 'zoe' < 'água')

    let names = ['Caio', 'Ana', 'Bia']
    print(first(names))
    names.sort()
    print(names)

    for letter in 'a7':
        print(is_digit(letter))
