# Calls and values in functions with effects follow the rules of any function:
# a call reads its receiver first, and a value converts to the type of its place.
effect Prices:
    fn of(product: string) -> int32:
        ...

class Cart:
    pub owner: string
    pub prices: list[int32] = []

    fn new(owner: string):
        self.owner = owner

class Shop:
    pub cart: Cart

    fn new(cart: Cart):
        self.cart = cart

fn buy(shop: Shop, product: string) -> None & {Prices}:
    # `shop.cart.prices` is read before the handler answers, so the price goes
    # to the cart of that moment, even if the handler opens another cart.
    shop.cart.prices.append(perform Prices.of(product))

# The price is an `int32`. It converts to the union where the function returns it.
fn price_or_note(product: string) -> Union[int32, string] & {Prices}:
    if product == 'gift':
        return 'free'
    return perform Prices.of(product)

fn show(value: Union[int32, string]) -> string:
    return match value:
        price: int32 => `costs {price}`
        note: string => note

fn main() -> None:
    let first = Cart('Ana')
    let shop = Shop(first)
    handle buy(shop, 'tea'):
        effect Prices.of(product):
            shop.cart := Cart('Bia')
            return resume 12
    print(`{first.owner}: {first.prices}`)
    print(`{shop.cart.owner}: {shop.cart.prices}`)

    let notes: string = handle `tea {show(price_or_note('tea'))}, gift {show(price_or_note('gift'))}`:
        effect Prices.of(product) => resume 12
    print(notes)
