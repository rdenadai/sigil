fn midpoint() -> int32:
    print('middle')
    return 5

fn main() -> None:
    let inside = 0 < midpoint() < 10
    print(inside)

    let descending = 10 > 5 >= 5 > 1
    print(descending)

    let short_circuit = 10 < 5 < midpoint()
    print(short_circuit)
