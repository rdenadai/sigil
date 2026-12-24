# `perform` can stand wherever an expression can: in a junction, a guard, a template or the expression of a `handle`.

effect Prices:
    fn of(product: string) -> int32:
        ...

class Basket:
    pub total: int32 = 0
    fn add(self, product: string) -> None & {Prices}:
        self.total += perform Prices.of(product)

fn parse(line: string) -> Result[int32, string]:
    return line == '' ? Err('no budget') : Ok(int32(line.len()))

fn describe(budgets: any[int32]) -> string & {Prices}:
    # The operands run once, left to right; the comparison then runs for each member.
    if budgets < perform Prices.of('tea'):
        return `too small: {budgets}`
    let offers: all[int32] = all(perform Prices.of('tea'), perform Prices.of('gift'))
    return match budgets[0]:
        first if offers <= first => `{first} buys {offers}`
        _ => `{perform Prices.of('cake')} is too much`

fn fill(basket: Option[Basket]) -> string & {Prices}:
    # `add` returns None, and the Option tells whether it ran.
    let added = basket?.add('tea')
    return added is None ? 'no basket' : `total {basket?.total ?? 0}`

fn spend(line: string) -> Result[string, string]:
    # `try` leaves `spend`, so it stands before the `handle`, whose expression has two calls.
    let budget: int32 = try parse(line)
    return Ok(handle `{describe(any(budget, 12))}, {fill(Basket())}, {fill(None)}`:
        effect Prices.of(product) => resume int32(product.len()))

fn main() -> None:
    for line in ['12345', '1', '']:
        match spend(line):
            Ok(text) => print(text)
            Err(error) => print(error)
