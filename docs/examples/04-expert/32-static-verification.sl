# `sigil check --verify` proves every contract of this file with the solver z3.
# Without `--verify` the same contracts are checked when the program runs.

type Percent = int32 where 0 <= value <= 100

# `low + high` could be too large for int32. This sum never is, and the solver proves it.
pure fn middle(low: int32, high: int32) -> int32:
    requires 0 <= low <= high
    ensures low <= result <= high
    return low + (high - low) // 2

# A branch is a fact for the code in it: `Percent(...)` cannot stop the program here.
pure fn clamp(number: int32) -> Percent:
    ensures number < 0 or number > 100 or result == number
    if number < 0:
        return 0
    if number > 100:
        return 100
    return Percent(number)

# Code that calls a function with a contract knows only that contract, and has to keep `requires`.
pure fn quarter(high: int32) -> int32:
    requires high >= 0
    ensures 0 <= result <= high
    return middle(0, middle(0, high))

pure fn share(part: Percent, people: int32) -> int32:
    requires people != 0
    return part // people

enum Speed:
    Stopped
    Moving { distance: int32, time: int32 }

# A contract can read a value with cases, and an arm of a `match` is a fact like a branch.
pure fn average(speed: Speed) -> Option[int32]:
    ensures result is not None or speed == Speed.Stopped or match speed:
        Moving { time } => time <= 0
        _ => false
    return match speed:
        Moving { distance, time } if time > 0 => distance // time
        _ => None

# The solver knows nothing of the earlier iterations of a loop but its `invariant`. With `decreases` it also proves
# that the loop ends.
pure fn sum_to(n: int32) -> int64:
    requires n >= 0
    ensures result == int64(n) * (int64(n) + 1) // 2
    let total: int64 = 0
    let i = 0
    loop i < n:
        invariant 0 <= i <= n
        invariant total == int64(i) * (int64(i) + 1) // 2
        decreases n - i
        i += 1
        total += int64(i)
    return total

fn main() -> None:
    print(middle(2147483000, 2147483646))
    print(clamp(250))
    print(clamp(-3) + 1)
    print(quarter(100))
    print(share(clamp(90), 4))
    print(average(Speed.Moving { distance: 90, time: 4 }) ?? 0)
    print(average(Speed.Stopped) is None)
    print(sum_to(100))
