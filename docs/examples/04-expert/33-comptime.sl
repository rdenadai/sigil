# Compile-time execution: the compiler runs a `comptime` expression, and the program holds its value.
import std.math as math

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

# The function can use any value on the way. Only the result has to be a number, a text, or an array of them.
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
