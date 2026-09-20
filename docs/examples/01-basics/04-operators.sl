# Operators and assignment

fn main() -> None:
    let x: int32 = 1

    # Compound assignment updates an existing mutable variable.
    x += 2
    x -= 1
    x *= 3
    x /= 2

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
