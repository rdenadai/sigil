# Primitive types and literals

fn main() -> None:
    # Integers, floats, byte, bool, string, complex.
    let n: int32 = 42
    let pi: float64 = 3.14
    let flag: bool = true
    let letter: byte = b'A'
    let text: string = 'Sigil'
    let z: complex = 1 + 2i

    # None infers Option[Unknown]; explicit Option documents intent.
    let placeholder: Option[int32] = None

    # Underscores are ignored inside numeric literals.
    let big: int32 = 1_000_000
