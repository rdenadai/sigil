# Named and default arguments

# A parameter can supply a default expression. Defaults are evaluated at each
# call, only when the argument is omitted, and may reference earlier parameters.
fn add(left: int32, right: int32 = left + 1) -> int32:
    return left + right

# Mixed positional + named calls: positional first, named after.
fn scale(value: int32, factor: int32 = 2, offset: int32 = 0) -> int32:
    return value * factor + offset

# A literal argument, default, or returned value takes a narrower declared
# integer type when it fits.
fn step(delta: int8 = -1) -> int8:
    if delta == 0:
        return 127
    return delta

# `-> Self` is the implicit constructor return type when omitted.
class Greeter:
    prefix: string

    fn new(prefix: string) -> Self:
        self.prefix = prefix
        return self

    # Method with no explicit `self`: the compiler injects one.
    fn greet() -> string:
        return self.prefix

fn main() -> int32:
    let a = add(40, right=2)
    let b = add(left=40)
    let c = add(10, 5)
    let d = scale(10)
    let e = scale(10, offset=100)
    let f = scale(10, factor=3)
    print(d)
    print(e)
    print(f)
    let result = a + b + c + d + e + f
    print(result)
    print(step(-128))
    print(step())
    print(step(0))

    let hi: Greeter = Greeter('Hello')
    print(hi.greet())
    return result
