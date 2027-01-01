# SEP-122: coverage. Run it with `sigil test --cov --cov-branch --cov-report=term-missing`.
# The second test runs line 7 and the false outcome of the `if`: without it the run reports 2 of 3 lines and 1 of 2 branches.

fn price_after_discount(price: int32, free: bool) -> int32:
    if free:
        return 0
    return price

test 'free item':
    assert price_after_discount(80, true) == 0

test 'paid item':
    assert price_after_discount(80, false) == 80

print(price_after_discount(80, false))
