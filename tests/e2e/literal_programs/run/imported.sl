# The conversion reads the private names of its module, and the importer renames the suffix.
from _units import m as metres, side, marks, s

fn main() -> None:
    print(2metres)
    print(-1side)
    print(3marks)
    print(5_000_000_000s)
