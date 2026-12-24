# Arithmetic on objects and records through `Addable`, `Subtractable`, `Multipliable`, `Divisible`, and `Negatable`

# `a + b` calls `add`, `a - b` calls `subtract`, and `-a` calls `negate`.
class Money:
    pub cents: int64

    pub fn new(cents: int64):
        self.cents = cents

    pub fn add(self, other: Money) -> Money:
        return Money(self.cents + other.cents)

    pub fn subtract(self, other: Money) -> Money:
        return Money(self.cents - other.cents)

    pub fn negate(self) -> Money:
        return Money(-self.cents)

    # An operator has one type on both sides, so another factor needs a method with a name.
    pub fn times(self, count: int64) -> Money:
        return Money(self.cents * count)

    pub fn to_string(self) -> string:
        return `{self.cents} cents`

class Account:
    pub balance: Money = Money(0)

# A record that derives an operation applies it to each field.
@derive(Addable, Subtractable, Negatable)
record Vector:
    x: float64
    y: float64

# The operation checks the condition of a refined field, as a literal of the record does.
type Percent = int32 where value >= 0 and value <= 100

@derive(Addable)
record Progress:
    done: Percent

# A bound gives the operator to a type parameter. Numbers, matrices, objects, and records take part.
fn total[T: Addable](first: T, rest: list[T]) -> T:
    let sum = first
    for value in rest:
        sum += value
    return sum

fn distance[T: Subtractable & Negatable & Comparable](a: T, b: T) -> T:
    return a < b ? -(a - b) : a - b

fn main() -> None:
    let price = Money(250)
    print(price + price.times(3) - Money(50))
    print(-price)

    # `a += b` is `a := a.add(b)`: a new object, so `before` keeps its value.
    let before = price
    price += Money(1)
    print(`{before}, {price}`)

    let account = Account()
    account.balance += price
    print(account.balance)

    let step = Vector { x: 1.5, y: -2.0 }
    print(step + step)
    print(-(step - Vector { x: 0.5, y: 0.0 }))
    print(Progress { done: 40 } + Progress { done: 25 })

    print(total(price, [Money(4), Money(5)]))
    print(total(step, [step, step]))
    print(total(1, [2, 3]))
    let row: Matrix[int32] = m![1, 2]
    print(total(row, [row]))
    print(distance(3, 8))

    # The numbers have the methods, too. The result keeps the type, and traps when it does not fit.
    print((7).add(3))
    print(byte(200).add(byte(55)))
