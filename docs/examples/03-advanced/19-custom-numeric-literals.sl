# Custom numeric literals

# Domain types can attach a suffix to numeric literals via `literal`.
record Meter:
    value: float64

literal m: Meter = Meter { value: $value }

# Distance expressed with the `m` suffix.
let distance: Meter = 10m

# Time expressed with the `s` suffix.
literal s: float64 = $value
let elapsed: float64 = 3.5s

fn main() -> none:
    print(distance.value)
    print(elapsed)
