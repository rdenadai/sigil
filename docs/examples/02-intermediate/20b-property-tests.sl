# Property tests: a test with parameters runs with many generated values.
# Run the tests with `sigil test <this file>`. A normal build runs main, which uses the same generators.

from std.testing import Draw, frequency, list_of

record Order:
    item: string
    count: int32

fn total(orders: list[Order]) -> int64:
    let sum: int64 = 0
    for order in orders:
        sum += int64(order.count)
    return sum

# Join the orders of the same item, in the order in which each item first appears.
fn merge(orders: list[Order]) -> list[Order]:
    let counts: map[string, int32] = {}
    for order in orders:
        counts.set(order.item, counts.get(order.item, 0) + order.count)
    let merged: list[Order] = []
    for item in counts.keys():
        merged.append(Order { item: item, count: counts.get(item, 0) })
    return merged

# The values of parameters without `from` come from the generator of their type.
test 'reverse twice gives the list back'(items: list[string]):
    let other: list[string] = []
    for item in items:
        other.append(item)
    other.reverse()
    other.reverse()
    assert_eq(other, items)

# A record has no generator of its own. A function that performs Draw makes one.
fn item_name() -> string & {Draw}:
    let names = ['pen', 'ink', 'pad']
    return names.get(perform Draw.choice(3))

fn few() -> int32 & {Draw}:
    return perform Draw.int32(1, 9)

fn many() -> int32 & {Draw}:
    return perform Draw.int32(100, 1000)

fn orders() -> Order & {Draw}:
    # Nine small orders for each large one.
    return Order { item: item_name(), count: frequency([9, 1], [few, many]) }

test 'merge keeps the total'(found: list[Order] from list_of(orders)):
    assert_eq(total(merge(found)), total(found))

test 'merge leaves one order per item'(found: list[Order] from list_of(orders)):
    let seen: set[string] = {}
    for order in merge(found):
        assert seen.add(order.item)

fn main() -> None:
    # Outside a test, a handler of your own answers the draws.
    let sample: list[Order] = handle list_of(orders):
        effect Draw.int32(low, high) => resume low
        effect Draw.int64(low, high) => resume low
        effect Draw.float64(low, high) => resume low
        effect Draw.bool() => resume false
        effect Draw.size() => resume 2
        effect Draw.choice(count) => resume count - 1
    for order in merge(sample):
        print(`{order.count} {order.item}`)
