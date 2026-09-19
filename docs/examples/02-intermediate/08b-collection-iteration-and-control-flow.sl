# Collection iteration and control flow

fn sum_array() -> int32:
    # Static array: indexed iteration with `continue` to skip a value.
    let values: array[int32, 3] = ![7, 35, 5]
    let total: int32 = 0
    for value in values:
        if value == 5:
            continue
        total += value
    return total


fn sum_set() -> int32:
    # Set traversal sums the deduplicated members.
    let unique: set[int32] = {7, 35}
    let seen: int32 = 0
    for entry in unique:
        seen += entry
    return seen


fn pick_map() -> int32:
    # Map lookup with `break` once a key matches.
    let counts: map[int32, int32] = {1: 10, 2: 20, 3: 30}
    let picked: int32 = 0
    for key in [1, 2, 3]:
        if key == 2:
            picked := counts.get(key, 0)
            break
    return picked


fn main() -> int32:
    return sum_array() + sum_set() + pick_map()
