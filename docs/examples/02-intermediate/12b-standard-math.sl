import std.numbers.math as math
from std.numbers.math import PI
from std.numbers.math import sqrt

fn main() -> None:
    print(math.clamp(x=7, low=0, high=5))
    print(math.degrees(PI))
    print(math.is_finite(PI))
    print(sqrt(16))
    print(math.floor(2.7))
    print(math.round(2.5))
    print(math.hypot(3, 4))
    print(math.cbrt(-27))
    print(math.pow(2, 10))
    print(math.log10(1000))
    print(math.degrees(math.atan2(y=1, x=1)))
    print(math.sin(PI / 2))
    let smallest = math.INFINITY
    let values: list[float64] = [2.5, -1.5, 4.0]
    for value in values:
        smallest := min(smallest, value)
    print(smallest)
    print(math.is_nan(math.NAN))
