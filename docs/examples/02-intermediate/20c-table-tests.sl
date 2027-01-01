# SEP-122: rows, explicit cases and generated values. Run it with `sigil test`.
# The native compiler builds this program; the Python reference compiler does not.
from std.language.testing import Draw

const PRICES: list[tuple[int32, int32, int32]] = [(10, 2, 20), (0, 5, 0)]

# A generator is a source too: each evaluation gets a new cursor.
fn multiples() -> Iterator[int32]:
    for n in 1..4:
        yield n * 5

fn total(price: int32, count: int32) -> int64:
    return int64(price) * int64(count)

fn quantity() -> int32 & {Draw}:
    return perform Draw.int32(1, 9)

fn cart() -> list[int64]:
    let items: list[int64] = []
    return items

@parametrize(PRICES)
test 'total'(price: int32, count: int32, expected: int32):
    assert total(price, count) == int64(expected)

@parametrize(multiples())
test 'five of them'(count: int32):
    assert total(5, count // 5) == int64(count)

@parametrize(price={'refund': -30, 'sale': 30})
test 'one unit costs its price'(price: int32):
    assert total(price, 1) == int64(price)

@inject(cart)
@given(count=quantity())
@case([1, 9])
test 'adding an item'(cart: list[int64], count: int32):
    cart.append(total(5, count))
    assert cart.len() == 1

fn main() -> None:
    print(total(10, 2))
