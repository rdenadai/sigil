# Equality and hashing: `equals` and `hash`, and the protocols Equatable and Hashable

class Money:
    pub cents: int64
    pub note: string

    pub fn new(cents: int64, note: string):
        self.cents = cents
        self.note = note

    # `==`, `in`, `contains`, sets and map keys all use it. The note does not count.
    pub fn equals(self, other: Self) -> bool:
        return self.cents == other.cents

    # Equal objects need equal hashes, so it leaves the note out too.
    pub fn hash(self) -> int64:
        return hash(self.cents)

    pub fn to_string(self) -> string:
        return `{self.cents} cents`

# A subclass keeps the equality of its base class.
class Coin(Money):
    pub year: int32 = 2026

# Without `equals`, an object is equal only to itself.
class Session:
    pub user: string = 'ana'

fn distinct[T: Hashable](values: list[T]) -> int64:
    let seen: set[T] = {}
    for value in values:
        seen.add(value)
    return seen.len()

fn all_equal[T: Equatable](values: list[T], expected: T) -> bool:
    for value in values:
        if not value.equals(expected):
            return false
    return true

fn main() -> None:
    let lunch = Money(1250, 'lunch')
    let dinner = Money(1250, 'dinner')
    print(lunch == dinner)
    print(lunch is dinner)
    print(dinner in [Money(100, 'tip'), lunch])
    print((lunch, 1) == (dinner, 1))

    # The set keeps the first of two equal elements.
    let amounts = {lunch, dinner, Money(100, 'tip')}
    print(amounts)
    let places = {lunch: 'home'}
    print(places.get(dinner, 'nowhere'))

    let coin: Money = Coin(1250, 'found')
    print(coin == lunch)
    print(hash(coin) == hash(lunch))

    print(Session() == Session())
    let session = Session()
    print(session == session)

    print(distinct([lunch, dinner]))
    print(distinct(['a', 'b', 'a']))
    print(distinct([(1, 'x'), (1, 'x')]))
    print(all_equal([lunch, dinner], coin))
    print(all_equal([[1, 2], [1, 2]], [1, 2]))
