# Functions and lambdas

# `fn` and `function` are equivalent keywords.
fn add(x: int32, y: int32) -> int32:
    return x + y

function mul(x: int32, y: int32) -> int32:
    return x * y

# Zero-parameter curried lambda.
const always_zero: callable = lambda => 0

# Typed lambda with parameters and a return type.
const apply_twice: callable = lambda f: callable, x: int32 -> int32 => f(f(x))

# Block-style lambda with explicit `fn` body.
fn increment(x: int32) -> int32:
    let next: int32 = x + 1
    return next

const inc_ref: callable = increment

fn main() -> none:
    print(add(2, 3))
    print(mul(4, 5))
    print(apply_twice(always_zero, 99))
    print(inc_ref(10))
