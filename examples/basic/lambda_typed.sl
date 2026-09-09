# Typed parameters and return type appear before the `=>` body.
const add: callable = lambda a: int32, b: int32 -> int32 => a + b

fn main() -> none:
    const total = add(2, 3)
