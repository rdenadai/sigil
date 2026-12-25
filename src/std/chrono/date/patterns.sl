# The patterns of std.chrono.date. They have a module of their own, with no import, because the compiler evaluates it to
# check the patterns of a program.
module std.chrono.date.patterns

# The letters of `format` and `parse`, such as 'DD/MM/YYYY'. Text in brackets is no letter.
export type Pattern = string where has_only_known_letters(value)

const LETTERS = [
    'YYYY', 'YY', 'MMMM', 'MMM', 'MM', 'M', 'DD', 'D', 'dddd', 'ddd', 'HH', 'H', 'hh', 'h', 'A', 'mm', 'm', 'ss',
    's', 'SSS', 'Z'
]

# Letters or text of a pattern
export record Piece:
    is_text: bool
    text: string

# `format` and `parse` read a pattern the same way: the same letter again belongs to the letters before it.
export pure fn pieces(pattern: string) -> list[Piece]:
    let found: list[Piece] = []
    let quoted = false
    let before = c' '
    for symbol in pattern:
        if quoted and symbol == c']' or not quoted and symbol == c'[':
            quoted := not quoted
        else:
            let is_text = quoted or not is_letter(symbol) and symbol != c']'
            let last = found.len() - 1
            if last >= 0 and found.get(last).is_text == is_text and (is_text or symbol == before):
                found.set(last, Piece { is_text: is_text, text: `{found.get(last).text}{symbol}` })
            else:
                found.append(Piece { is_text: is_text, text: `{symbol}` })
        before := symbol
    if quoted:
        found.append(Piece { is_text: false, text: '[' })
    return found

pure fn has_only_known_letters(pattern: string) -> bool:
    for piece in pieces(pattern):
        if not piece.is_text and not LETTERS.contains(piece.text):
            return false
    return true

export pure fn is_letter(symbol: char) -> bool:
    return c'a' <= symbol <= c'z' or c'A' <= symbol <= c'Z'
