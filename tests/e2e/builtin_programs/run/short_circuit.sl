fn seen(value: int32) -> bool:
    print('read', value)
    return value > 1

fn main() -> None:
    print(some([1, 2, 3], seen))
    print(every([1, 2, 3], seen))
