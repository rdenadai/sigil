# A collection whose elements need a wider type is converted by copying

fn total(values: list[int64]) -> int64:
    let sum: int64 = 0
    for value in values:
        sum += value
    return sum

fn main() -> None:
    let small: list[int32] = [3, 4]
    let wide: list[int64] = small

    # `wide` has its own storage: each list grows without the other
    small.append(5)
    print(wide)
    print(small)

    # Arguments, nested values, and single elements follow the same rule
    print(total(small))
    let nested: list[list[int64]] = [small, wide]
    print(len(nested))
    let extra: int32 = 6
    wide.append(extra)
    print(wide)

    # The same element type needs no conversion, so both names share one list
    let alias: list[int32] = small
    alias.append(7)
    print(len(small))
