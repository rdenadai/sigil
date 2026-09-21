# Modules and imports

# Parser-only syntax examples. Module loading and symbol resolution are not
# implemented yet, so this file is expected to fail semantic analysis.
import stdlib.math

# Import a single name.
from math import sqrt

# Import with an alias.
from math import sqrt as root

# Import multiple names from one module.
from app.math import sqrt, pow as power

fn main() -> None:
    # This body is illustrative; imports are not currently resolved.
    let value: int32 = 4
    print(value)
