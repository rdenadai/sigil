# Collections and generics

fn main() -> None:
    # Lists: dynamic-length homogeneous collection.
    let primes: list[int32] = [2, 3, 5, 7]
    let wide: list[int64] = [10, 20, 30]
    let precise: list[float64] = [1.5, 2.5]
    let flags: list[bool] = [true, false]

    # Arrays: compile-time-sized homogeneous collection with `![...]`.
    let fixed: array[int32, 3] = ![10, 20, 30]

    # Tuples: heterogeneous positional values.
    let fixed_tuple: tuple[int32, int32] = (10, 20)
    let variadic_tuple: tuple[int32, ...] = (1, 2, 3, 4)

    # Sets: unique unordered values.
    let tags: set[string] = {'red', 'green', 'blue'}
    let scores: set[float64] = {1.0, 2.0}

    # Maps: keyed by a typed key.
    let users: map[int32, string] = {1: 'Ana', 2: 'Bia'}
    let totals: map[int64, int64] = {1: 100}

    print(primes)
    print(fixed)
    print(fixed_tuple)

    # Tuples compare element by element.
    print(fixed_tuple == (10, 20))
    print((1, 'one') != (1, 'uno'))
