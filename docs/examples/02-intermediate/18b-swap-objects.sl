# Destructuring a tuple literal gives each name the value itself.

class Counter:
    pub count: int32 = 0

fn main() -> None:
    let today = [1, 2]
    let yesterday = [9]

    # Both values are read first, so this is a swap. The lists stay the same lists.
    (today, yesterday) := (yesterday, today)
    today.append(10)
    print(today)  # [9, 10]
    print(yesterday)  # [1, 2]

    # `same` is the object of `counter`, as with `let same = counter`.
    let counter = Counter()
    let (same, label) = (counter, 'visits')
    same.count := 3
    print(`{label}: {counter.count}`)  # visits: 3

    # Here a name holds the tuple, and a tuple keeps frozen copies.
    let pair = (today, label)
    today.append(11)
    print(pair)  # ([9, 10], visits)
