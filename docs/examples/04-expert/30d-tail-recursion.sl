# Consecutive tail calls reuse the frame, including entry checks.
fn total(n: int64, acc: int64 = 0) -> int64:
    requires 0 <= n <= 10000000
    decreases n
    if n == 0:
        return acc
    return total(n - 1, acc + n)

fn main() -> None:
    print(total(0))
    print(total(10000000))
