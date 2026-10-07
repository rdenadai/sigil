# Custom numeric literals

# Domain types can attach a suffix to numeric literals via `literal`.
record Meter:
    value: float64

literal m: Meter = Meter { value: $value }

# Time conversion returns a numeric value for arithmetic.
literal s: float64 = $value

fn main() -> None:
    # Distance expressed with the `m` suffix.
    let distance: Meter = 10m
    let negative_distance: Meter = -10m

    # Time expressed with the `s` suffix.
    let elapsed: float64 = 3.5s
    print(distance.value)
    print(negative_distance.value)
    print(elapsed)
    print(50s - 10s)
    print(50s - (-10s))
    print(-10s)
    print(-(-10s))
    print(-(10s))
