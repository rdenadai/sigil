# Operators and assignment

fn main() -> None:
    let x: int32 = 1

    # Compound assignment updates an existing mutable variable.
    x += 2
    x -= 1
    x *= 3
    x /= 2
    x **= 2

    # A numeric literal takes the type of the other operand.
    let total: int64 = 5_000_000_000
    total += 1
    let ratio: float64 = 0.5
    let scaled: float64 = ratio * 4

    # Walrus assigns and yields the assigned value.
    let assigned: int32 = (x := 5)

    # Postfix increment and decrement.
    x++
    x--

    # Bitwise and shift operators compose with arithmetic.
    let mask: int32 = 3 & 1
    let shifted: int32 = mask << 2

    # Homogeneous ternaries evaluate only the selected branch.
    let selected: int32 = true ? x : 0

    print(x)
    print(total)
    print(scaled)
    print(shifted)
    print(selected)

    # `/` gives a float, `//` rounds down, and `%` takes the divisor's sign.
    print(7 / 2)
    print(-7 // 2)
    print(-7 % 2)

    # `in` tests membership and `is` compares references.
    let names = ['Ana', 'Bia']
    let alias = names
    print('Bia' in names)

    # A literal beside `in` or `==` takes the type of the other side.
    let id: int64 = 4
    let rates: list[float64] = [1.0, 0.5]
    print(id in [1, 4] and id not in (2, 3))
    print(rates == [1, 0.5])
    print(alias is names)
