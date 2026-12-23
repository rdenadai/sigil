# Primitive types and literals

fn main() -> None:
    # Integers, floats, byte, bool, string, complex.
    let n: int32 = 42
    let pi: float64 = 3.14
    let flag: bool = true
    let letter: byte = b'A'
    let text: string = 'Sigil'
    let z: complex = 1 + 2i
    let real_only: complex = complex(real=3)
    let imag_only: complex = complex(imag=4)

    # None infers Option[Unknown]; explicit Option documents intent.
    let placeholder: Option[int32] = None

    # Underscores are ignored inside numeric literals.
    let big: int32 = 1_000_000

    print(n)
    print(z)
    print(placeholder is None)
    print(big)

    # A literal takes the type its use expects. Without one, a float literal is
    # a float32, and an integer literal is an int32, or an int64 when it needs to be.
    let exact: float64 = 0.1
    let short = 0.1
    let long = 5_000_000_000
    print(exact)
    print(float64(short))
    print(float64(1 / 3))
    print(long + 1)
