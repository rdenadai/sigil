# Local module imports and aliases
import app.math
from app.math import double as twice

fn main() -> None:
    print(app.math.double(3))
    print(twice(4))
