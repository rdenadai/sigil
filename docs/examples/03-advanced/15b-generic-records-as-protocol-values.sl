# Generic records used as field-only protocol values

# A generic record can satisfy a field-only protocol for each specialization.
protocol Container:
    value: int32

record Box[T]:
    value: T

fn read(value: Container) -> int32:
    return value.value

fn main() -> int32:
    let int_box: Box[int32] = Box { value: 13 }
    let another: Box[int32] = Box { value: 7 }
    return read(int_box) + read(another)
