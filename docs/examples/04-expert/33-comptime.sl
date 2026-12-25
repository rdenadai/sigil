# Compile-time execution: the compiler runs a `comptime` expression, and the program holds its value.
import std.numbers.math as math

# The same function works at compile time and at run time.
pure fn power(base: int64, exponent: int64) -> int64:
    return exponent == 0 ? 1 : base * power(base, exponent - 1)

# A `comptime` value is a constant, so it can be the length of an array.
const SIZE = comptime power(2, 3)

# The whole table is data of the program: no code fills it at the start.
fn sine_table() -> array[float64, 5]:
    const step = math.PI / 8.0
    return ![math.sin(0.0), math.sin(step), math.sin(step * 2.0), math.sin(step * 3.0), math.sin(step * 4.0)]

const SINES = comptime sine_table()

# The function can use any value on the way. Only the result has to be one that a literal can write.
fn primes(limit: int32) -> string:
    let found: list[string] = []
    for number in 2..limit:
        let divisor = 2
        loop divisor * divisor <= number and number % divisor != 0:
            divisor += 1
        if divisor * divisor > number:
            found.append(`{number}`)
    return ' '.join(found)

const PRIMES = comptime primes(40)

# Records, enums, tuples, options and collections are results, too. The program does not split the text.
enum Rule:
    Every
    Port { number: int32 }

record Route:
    name: string
    rules: list[Rule]

fn routes(text: string) -> map[string, Route]:
    let found: map[string, Route] = {}
    for line in text.split(';'):
        let parts = line.split('=')
        let rules = [Rule.Every]
        if parts.get(1) != '*':
            rules := [Rule.Port { number: int32(parts.get(1)) }]
        found.set(parts.get(0), Route { name: parts.get(0), rules: rules })
    return found

const ROUTES = comptime routes('web=8080;all=*')

# The names of a tuple are constants.
fn size() -> tuple[int32, int32]:
    return (3, 2)

const (WIDTH, HEIGHT) = comptime size()

# A collection is new each time the expression runs, as `[1, 2]` is.
fn counted() -> int64:
    let numbers = comptime [1, 2]
    numbers.append(3)
    return len(numbers)

# A failed `assert` is a compile error, so this constant proves a fact about the program.
fn checked(value: int64) -> bool:
    assert power(value, 2) < 1000
    return true

const FITS = comptime checked(SIZE)

fn main() -> None:
    let powers: array[int64, SIZE] = ![1, 2, 4, 8, 16, 32, 64, 128]
    print(powers)
    print(SINES)
    print(PRIMES)
    print(FITS)

    # A local `const` made of known values can be an argument.
    const digits = 6
    print(comptime power(10, digits) + 1)
    # The call without `comptime` runs when the program runs.
    print(power(3, 4))
    print(ROUTES)
    let row: array[int32, WIDTH] = ![HEIGHT, HEIGHT, HEIGHT]
    print(row)
    print([counted(), counted()])
