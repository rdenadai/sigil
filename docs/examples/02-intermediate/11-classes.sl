# Classes

class Counter:
    value: int32 = 0
    pub label: string = 'default'

    fn new(value: int32, label: string) -> Counter:
        self.value := value
        self.label := label
        return self

    pub fn increment(self, by: int32) -> None:
        self.value := self.value + by


class BankAccount(Counter):
    owner: string = 'unknown'

    fn set_owner(self, name: string) -> None:
        self.owner := name


class Circle:
    radius: float64 = 1.0

    # Method with no explicit `(self)` parameter list: the compiler supplies
    # one implicitly. Same-name methods require the `override` keyword.
    fn area() -> float64:
        return float64(3.14) * self.radius * self.radius


fn main() -> None:
    let c: Counter = Counter(label='default', value=10)
    c.increment(5)
    print(c.value)
    print(c.label)

    let s: Circle = Circle()
    print(s.area())
