# Collections and generics

fn main() -> none:
    # Lists: dynamic-length homogeneous collection.
    let primes: list[int32] = [2, 3, 5, 7]

    # Arrays: fixed-size homogeneous collection with `![...]`.
    let fixed: array[int32] = ![10, 20, 30]

    # Tuples: heterogeneous positional values.
    let fixed_tuple: tuple[int32, int32] = (10, 20)
    let variadic_tuple: tuple[int32, ...] = (1, 2, 3, 4)

    # Sets: unique unordered values.
    let tags: set[string] = {'red', 'green', 'blue'}

    # Maps: keyed by a typed key.
    let users: map[int32, string] = {1: 'Ana', 2: 'Bia'}

    print(primes)
    print(fixed)
    print(fixed_tuple)
