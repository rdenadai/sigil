# Primitive types and literals

fn main() -> none:
    # Integers, floats, byte, bool, string, complex.
    let n: int32 = 42
    let pi: float64 = 3.14
    let flag: bool = true
    let letter: byte = b'A'
    let text: string = 'Sigil'
    let z: complex = 1 + 2i

    # `none` for values without a concrete type yet.
    let placeholder = none

    # Underscores are ignored inside numeric literals.
    let big: int32 = 1_000_000
