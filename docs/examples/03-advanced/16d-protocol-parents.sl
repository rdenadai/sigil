# Protocols that extend others, several bounds, and static requirements

protocol Named:
    fn name(self) -> string

protocol Priced:
    fn cents(self) -> int64

# A Product needs the members of both parents, and one of its own.
protocol Product(Named, Priced):
    fn stock(self) -> int32

# A static requirement is called on the type, so this protocol is only a bound.
protocol Empty:
    static fn empty() -> Self

class Book:
    title: string
    price: int64

    fn new(title: string, price: int64):
        self.title = title
        self.price = price

    pub static fn empty() -> Book:
        return Book('untitled', 0)

    pub fn name(self) -> string:
        return self.title

    pub fn cents(self) -> int64:
        return self.price

    pub fn stock(self) -> int32:
        return 3

fn label(item: Named) -> string:
    return `<{item.name()}>`

# `T` satisfies both bounds, so `item` has the methods of both.
fn tag[T: Named & Priced](item: T) -> string:
    return `{item.name()}: {item.cents()}`

fn first_or_empty[T: Named & Empty](items: list[T]) -> T:
    if len(items) == 0:
        return T.empty()
    return items.get(0)

fn main() -> None:
    let product: Product = Book('Dune', 990)
    print(`{product.name()} {product.cents()} {product.stock()}`)

    # A Product is also a Named: the same object, seen through the parent.
    let named: Named = product
    print(label(named))
    print(label(product))

    print(tag(Book('Emma', 550)))
    print(first_or_empty([Book('Ulysses', 700)]).name())
    let nothing: list[Book] = []
    print(first_or_empty(nothing).name())
