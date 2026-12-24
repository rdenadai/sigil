# `decreases` of a function (SEP-055): why its recursion ends.

# The value is at least 0 when the function starts, and smaller in each call that it makes to itself.
pure fn gcd(a: int32, b: int32) -> int32:
    requires a >= 0 and b >= 0
    decreases b
    return b == 0 ? a : gcd(b, a % b)

# It can be any integer that the parameters give.
fn countdown(low: int32, high: int32) -> None:
    requires low <= high
    decreases int64(high) - int64(low)
    print(high)
    if low < high:
        countdown(low, high - 1)

# Two functions that call each other compare their values, so both of them need one.
pure fn is_even(n: int32) -> bool:
    requires n >= 0
    ensures result == (n % 2 == 0)
    decreases n
    return n == 0 or is_odd(n - 1)

pure fn is_odd(n: int32) -> bool:
    requires n >= 0
    ensures result == (n % 2 == 1)
    decreases n
    return n > 0 and is_even(n - 1)

fn main() -> None:
    print(gcd(84, 36))
    countdown(1, 3)
    print(is_even(10))
