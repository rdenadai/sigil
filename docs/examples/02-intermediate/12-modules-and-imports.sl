# Modules and imports

# Import a module namespace.
import stdlib.math

# Import a single name.
from math import sqrt

# Import with an alias.
from math import sqrt as root

# Import multiple names from one module.
from app.math import sqrt, pow as power

fn main() -> None:
    # The imported names are visible at the module level.
    let value: int32 = 4
    print(value)
