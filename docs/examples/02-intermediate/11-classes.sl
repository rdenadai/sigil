# Classes

class Counter:
    value: int32 = 0
    pub label: string = 'default'

    fn new(initial: int32) -> Counter:
        self.value := initial
        return self

    pub fn increment(self, by: int32) -> none:
        self.value := self.value + by


class BankAccount(Counter):
    owner: string = 'unknown'

    fn set_owner(self, name: string) -> none:
        self.owner := name


class Circle:
    radius: float64 = 1.0

    fn area(self) -> float64:
        return 3.14 * self.radius * self.radius


fn main() -> none:
    let c: Counter = Counter(10)
    c.increment(5)
    print(c.value)
    print(c.label)

    let s: Circle = Circle(2.0)
    print(s.area())
