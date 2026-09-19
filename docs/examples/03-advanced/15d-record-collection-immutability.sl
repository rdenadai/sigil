# Records deep-copy and freeze their collection fields at construction

record Holder:
    values: list[int32]


fn main() -> int32:
    let source: list[int32] = [1, 2]
    let holder: Holder = Holder { values: source }

    # Mutating the original list does NOT affect the record's frozen snapshot.
    source.append(3)

    # Records compare structurally, including collection contents.
    let other: Holder = Holder { values: [1, 2] }
    if holder == other:
        return int32(holder.values.len()) - 1
    return 0
