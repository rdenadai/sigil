fn identity[T](value: T) -> T:
    return value

class Box[T]:
    value: T

    fn new(value: T):
        self.value = value

    # A static method names its own specialization.
    static fn of(value: T) -> Box[T]:
        return Box[T](value)

    fn get(self) -> T:
        return self.value

fn main() -> int32:
    let number: int32 = identity(40)
    let box: Box[int32] = Box[int32](number)
    return box.get() + Box[int32].of(2).get()
