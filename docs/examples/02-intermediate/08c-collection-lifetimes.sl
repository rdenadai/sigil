# Managed collection values can be aliased and returned

fn make_values() -> list[int32]:
    let values: list[int32] = [42]
    return values

fn main() -> int32:
    let first: list[int32] = make_values()
    let second: list[int32] = first
    return second.get(0)
