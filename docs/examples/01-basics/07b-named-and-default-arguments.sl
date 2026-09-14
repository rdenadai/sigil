# Named and default arguments

# A parameter can supply a default expression. Defaults are evaluated at each
# call, only when the argument is omitted, and may reference earlier parameters.
fn add(left: int32, right: int32 = left + 1) -> int32:
    return left + right

# Mixed positional + named calls: positional first, named after.
fn scale(value: int32, factor: int32 = 2, offset: int32 = 0) -> int32:
    return value * factor + offset

# `-> Self` is the implicit constructor return type when omitted.
class Greeter:
    prefix: string

    fn new(prefix: string) -> Self:
        self.prefix = prefix
        return self

    # Method with no explicit `self`: the compiler injects one.
    fn greet() -> int32:
        return 0

fn main() -> int32:
    let a: int32 = add(40, right=2)
    let b: int32 = add(left=40)
    let c: int32 = add(10, 5)
    let d: int32 = scale(10)
    let e: int32 = scale(10, offset=100)
    let f: int32 = scale(10, factor=3)

    let hi: Greeter = Greeter('Hello')
    return a + b + c + d + e + f
