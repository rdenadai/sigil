fn main() -> int32:
    let values: array[int32, 3] = ![7, 35, 5]
    let total: int32 = 0
    for value in values:
        if value == 5:
            continue
        total += value

    let unique: set[int32] = {7, 35}
    for entry in unique:
        total += entry

    let counts: map[int32, int32] = {1: 10, 2: 20, 3: 30}
    let picked: int32 = 0
    for key in [1, 2, 3]:
        if key == 2:
            picked := counts.get(key, 0)
            break

    # A `tuple[T, ...]` is a sequence too. Two names give the position and the element.
    let names: tuple[string, ...] = ('Ana', 'Bia')
    for index, name in names:
        print(`{index}: {name}`)
    return total + picked
