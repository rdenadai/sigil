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

fn both[T](first: T, second: T) -> list[T]:
    return [first, second]

fn main() -> int32:
    let rate: float64 = 0.25
    # A number literal takes the type of the value beside it, in any order.
    let rates: list[float64] = both(0.1, rate)
    print(rates)
    let number: int32 = identity(40)
    let box: Box[int32] = Box[int32](number)
    return box.get() + Box[int32].of(2).get()
