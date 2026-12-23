# Local module imports and aliases
import app.math
from app.math import Fraction, double as twice

# A type of a module is written with the module name.
fn ratio(value: app.math.Fraction) -> float64:
    return float64(value.top) / float64(value.bottom)

fn main() -> None:
    print(app.math.double(3))
    print(twice(4))
    print(ratio(Fraction { top: 1, bottom: 4 }))
