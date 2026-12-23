# Strings and interpolation

# A class with a `to_string` method can be interpolated.
class Temperature:
    degrees: int32

    fn new(degrees: int32):
        self.degrees = degrees

    fn to_string() -> string:
        return `{self.degrees} C`

fn main() -> None:
    # Single quotes delimit string literals.
    let name: string = 'Ana'

    # Backticks delimit interpolated templates.
    let greeting: string = `Hello, {name}!`

    # Escape sequences inside string literals.
    let newline: string = 'line one\nline two'
    let smile: string = '\u{1F642}'
    let nul: string = 'A\u{0000}B'
    let mark: char = c'\u{00E9}'

    # Nested expression in a template.
    let count: int32 = 3
    let banner: string = `count={count}, doubled={count * 2}`

    print(greeting)
    print(banner)
    print(smile)
    print(len(nul))
    print(mark)

    let today = Temperature(21)
    print(`now: {today}`)
