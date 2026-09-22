# Generic records used as field-only protocol values

# `Box[int32]` satisfies this field-only protocol because its value field is int32.
protocol Container:
    value: int32

record Box[T]:
    value: T

fn read(value: Container) -> int32:
    return value.value

fn main() -> int32:
    let int_box: Box[int32] = Box { value: 13 }
    let another: Box[int32] = Box { value: 7 }
    let result = read(int_box) + read(another)
    return result
