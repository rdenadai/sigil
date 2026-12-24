# The contract of a loop (SEP-055): what stays true, and why the loop ends.

fn sum_to(n: int32) -> int64:
    requires 0 <= n
    let total: int64 = 0
    let i = 0
    loop i < n:
        # Checked before the first test, and before each later one.
        invariant 0 <= i <= n
        invariant total == int64(i) * (int64(i) + 1) // 2, 'the sum of 1 to i'
        # At least 0 when an iteration starts, and smaller after each one.
        decreases n - i
        i += 1
        total += int64(i)
    return total

fn largest(numbers: list[int32]) -> int32:
    requires numbers.len() > 0
    let found = numbers.get(0)
    # In a loop over a range, the invariant names the next value of the variable.
    for i in 1..int32(numbers.len()):
        invariant numbers.contains(found) and i <= int32(numbers.len())
        found := max(found, numbers.get(i))
    return found

fn first_multiple(of: int32, above: int32) -> int32:
    requires 0 < of <= 1000 and 0 <= above <= 1000
    let candidate = above
    loop:
        decreases above + of - candidate
        candidate += 1
        if candidate % of == 0:
            break
    return candidate

fn main() -> None:
    print(sum_to(100))
    print(largest([3, 9, 4]))
    print(first_multiple(7, 30))
