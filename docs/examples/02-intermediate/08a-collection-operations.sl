# Collection operations supported by the current native pipeline

fn main() -> int32:
    let values: list[int32] = [7]
    values.append(35)

    let fixed: array[int32, 3] = ![1, 2, 3]
    fixed.set(1, 40)

    let unique: set[int32] = {7, 35}
    let counts: map[int32, int32] = {1: 10}
    counts.set(2, 20)

    for value in unique:
        print(value)
    print(values.get(0))
    print(values.get(1))
    print(fixed.get(1))
    print(fixed.contains(40))
    print(counts.get(2, 0))

    return values.get(0) + values.get(1)
