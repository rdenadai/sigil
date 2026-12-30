# The patterns of std.chrono.date. They have a module of their own, with no import, because the compiler evaluates it to
# check the patterns of a program.
module std.chrono.date.patterns

# The letters of `format` and `parse`, such as 'DD/MM/YYYY'. Text in brackets is no letter.
export type Pattern = string where has_only_known_letters(value)

const LETTERS = [
    'YYYY', 'YY', 'MMMM', 'MMM', 'MM', 'M', 'DD', 'D', 'dddd', 'ddd', 'HH', 'H', 'hh', 'h', 'A', 'mm', 'm', 'ss',
    's', 'SSS', 'Z'
]

# The usual pieces, so that reading a pattern makes few texts. The runs of a symbol are together, from the shortest.
const RUNS = [
    'Y', 'YY', 'YYY', 'YYYY', 'M', 'MM', 'MMM', 'MMMM', 'D', 'DD', 'd', 'dd', 'ddd', 'dddd', 'H', 'HH', 'h', 'hh', 'm',
    'mm', 's', 'ss', 'S', 'SS', 'SSS', 'A', 'Z', 'T', '/', '-', ':', ' ', '.', ','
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
                found.set(last, Piece { is_text: is_text, text: extended(found.get(last).text, symbol) })
            else:
                found.append(Piece { is_text: is_text, text: extended('', symbol) })
        before := symbol
    if quoted:
        found.append(Piece { is_text: false, text: '[' })
    return found

# Where the runs of a symbol start in `RUNS`, or -1
pure fn first_run(symbol: char) -> int64:
    return match symbol:
        c'Y' => 0
        c'M' => 4
        c'D' => 8
        c'd' => 10
        c'H' => 14
        c'h' => 16
        c'm' => 18
        c's' => 20
        c'S' => 22
        c'A' => 25
        c'Z' => 26
        c'T' => 27
        c'/' => 28
        c'-' => 29
        c':' => 30
        c' ' => 31
        c'.' => 32
        c',' => 33
        _ => -1

# The text with one more symbol
pure fn extended(text: string, symbol: char) -> string:
    let first = first_run(symbol)
    let place = first + text.len()
    if first >= 0 and place < RUNS.len():
        let known = RUNS.get(place)
        # The entry can be of the next symbol, and the text of `, ` and one more space is no run.
        if known.starts_with(text) and ends_in(known, symbol):
            return known
    return text == '' ? string(symbol) : `{text}{symbol}`

pure fn ends_in(text: string, symbol: char) -> bool:
    let last = c' '
    for each in text:
        last := each
    return last == symbol

pure fn has_only_known_letters(pattern: string) -> bool:
    for piece in pieces(pattern):
        if not piece.is_text and not LETTERS.contains(piece.text):
            return false
    return true

export pure fn is_letter(symbol: char) -> bool:
    return c'a' <= symbol <= c'z' or c'A' <= symbol <= c'Z'
