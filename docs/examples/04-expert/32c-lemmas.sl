# A lemma is a proof that the solver cannot find alone. `sigil check --verify` proves this file, and no program has the
# code of a lemma.

pure fn total(n: int32) -> int64:
    requires 0 <= n <= 1000
    ensures 0 <= result <= int64(n) * 1000
    decreases n
    return n == 0 ? 0 : int64(n) + total(n - 1)

# An induction: it is true for 0, and for every other number because it is true for the one before.
lemma fn closed_form(n: int32) -> None:
    requires 0 <= n <= 1000
    ensures total(n) * 2 == int64(n) * int64(n + 1)
    decreases n
    if n > 0:
        closed_form(n - 1)

lemma fn grows(a: int32, b: int32) -> None:
    requires 0 <= a <= b <= 1000
    ensures total(a) <= total(b)
    decreases b - a
    if a < b:
        grows(a, b - 1)

# From here a caller knows that this is `total`, without a loop and without a recursion.
pure fn quick_total(n: int32) -> int64:
    requires 0 <= n <= 1000
    ensures result == total(n)
    closed_form(n)
    return int64(n) * int64(n + 1) // 2

# The difference is never negative, so a type can say so.
type Count = int64 where value >= 0

pure fn between(a: int32, b: int32) -> Count:
    requires 0 <= a <= b <= 1000
    grows(a, b)
    return Count(total(b) - total(a))

# A clause knows one step of a recursion, which is all that this loop needs.
pure fn sum_first(items: list[int8], n: int64) -> int64:
    requires 0 <= n <= items.len() and n <= 1000
    ensures -128 * n <= result
    ensures result <= 127 * n
    decreases n
    return n == 0 ? 0 : sum_first(items, n - 1) + int64(items.get(n - 1))

pure fn sum(items: list[int8]) -> int64:
    requires items.len() <= 1000
    ensures result == sum_first(items, items.len())
    let found: int64 = 0
    let i: int64 = 0
    loop i < items.len():
        invariant 0 <= i <= items.len()
        invariant found == sum_first(items, i)
        decreases items.len() - i
        found += int64(items.get(i))
        i += 1
    return found

fn main() -> None:
    print(total(100))
    print(quick_total(100))
    print(between(3, 5))
    let prices: list[int8] = [5, 7, -2]
    print(sum(prices))
