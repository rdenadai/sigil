# Junctions

# `any` models alternatives; collapse succeeds if at least one holds.
fn any_positive(values: any[int32]) -> bool:
    return values > 0

# `all` models simultaneous requirements; collapse succeeds if all hold.
fn all_positive(values: all[int32]) -> bool:
    return values > 0

fn main() -> None:
    let maybe: any[int32] = any(1, -2, 3)
    let always: all[int32] = all(1, 2, 3)
    print(maybe)
    print(always)
