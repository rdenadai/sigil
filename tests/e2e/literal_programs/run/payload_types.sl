# The integer payload takes the type its use expects, as the float payload does.
fn twice(x: int64) -> int64:
    return x * 2

literal plain: int32 = $value
literal wide: int64 = $value
literal doubled: int64 = twice($value)
literal tiny: int8 = $value
literal octet: byte = $value
literal single: float32 = $value
literal precise: float64 = $value

fn main() -> None:
    print(2_147_483_647plain)
    print(-2147483648plain)
    print(5_000_000_000wide)
    print(9223372036854775807wide)
    print(-9223372036854775808wide)
    print(3_000_000_000doubled)
    print(127tiny)
    print(-128tiny)
    print(255octet)
    print(0xffwide)
    print(0b1010wide)
    print(0o17wide)
    print(1_000wide)
    print(1.5single)
    print(2.5e3precise)
    print(-(5plain))
    print(- 5plain)
