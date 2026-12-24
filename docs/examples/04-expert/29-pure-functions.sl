# Pure functions: the result depends only on the arguments, and a call leaves no trace.

const TAX_PERCENT: int64 = 20

class Cart:
    pub prices: list[int64] = []

    pub fn count(self) -> int64:
        return self.prices.len()

    pub fn to_string(self) -> string:
        return `{self.prices.len()} prices`

protocol Discount:
    pure fn apply(self, price: int64) -> int64

class HalfPrice:
    fn apply(self, price: int64) -> int64:
        return price // int64(2)

# No `pure` here: the compiler sees that it has no effect, so a pure function can call it.
fn with_tax(price: int64) -> int64:
    return price + price * TAX_PERCENT // 100

pure fn total(cart: Cart) -> int64:
    # A local can change. The parameter `cart` cannot.
    let sum: int64 = 0
    for price in cart.prices:
        sum += with_tax(price)
    return sum

pure fn sorted(values: list[int64]) -> list[int64]:
    let copy = [...values]
    copy.sort()
    return copy

# It can return a parameter early, and fill a new list otherwise.
pure fn without_zeros(values: list[int64]) -> list[int64]:
    if not values.contains(0):
        return values
    let kept: list[int64] = []
    for value in values:
        if value != 0:
            kept.append(value)
    return kept

# `& {}` asks for a pure function where a type is written.
pure fn change_all(values: list[int64], change: Callable[int64, int64] & {}) -> list[int64]:
    let changed: list[int64] = []
    for value in values:
        changed.append(change(value))
    return changed

pure fn discounted(price: int64, discount: Discount) -> int64:
    return discount.apply(price)

# The text of a value runs its `to_string`, so that method must have no effect either.
pure fn label(carts: list[Cart]) -> string:
    return `Carts: {carts}`

fn main() -> None:
    let cart = Cart()
    cart.prices.append(300)
    cart.prices.append(100)
    print(cart.count())
    print(total(cart))
    print(sorted(cart.prices))
    print(without_zeros([0, 5, 0]))
    print(change_all(cart.prices, with_tax))
    print(change_all(cart.prices, lambda price => price + 1))
    print(discounted(300, HalfPrice()))
    print(label([cart]))
    print(cart.prices)
