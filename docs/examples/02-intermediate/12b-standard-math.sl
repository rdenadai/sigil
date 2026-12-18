import std.math as math
from std.math import PI
from std.math import sqrt

fn main() -> None:
    print(math.clamp(x=7, low=0, high=5))
    print(math.degrees(PI))
    print(math.is_finite(PI))
    print(sqrt(16))
    print(math.floor(2.7))
    print(math.round(2.5))
