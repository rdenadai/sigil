fn main() -> none:
    # Compound assignments update an existing mutable variable.
    let x: int32 = 1
    x += 2
    x -= 1
    x *= 3
    x /= 2
    x++
    x--

    # Bitwise operations compose with normal arithmetic expressions.
    let mask: int32 = 3 & 1
    let shifted: int32 = mask << 2

    # Walrus assignment both assigns and yields the assigned value.
    let assigned: int32 = (x := shifted)
