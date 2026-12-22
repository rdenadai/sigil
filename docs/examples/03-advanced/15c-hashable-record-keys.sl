# Records as hashable map keys and deduplicated set values

record Key[T]:
    value: T


fn main() -> int32:
    # Records hash structurally: equal fields produce equal hashes.
    let values: map[Key[int32], int32] = {Key { value: 1 }: 10}
    let duplicate: Key[int32] = Key { value: 1 }
    values.set(Key { value: 1 }, 20)

    # Records deduplicate inside sets via the same hash.
    let unique: set[Key[int32]] = {Key { value: 1 }, Key { value: 1 }, Key { value: 2 }}

    return values.get(duplicate, 0) + int32(len(unique))
