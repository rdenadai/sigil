# Result and try

# `Result` carries either a success value or an error value.

# A quantity must be positive before we can add a spare item.
fn validate_quantity(quantity: int32) -> Result[int32, string]:
    if quantity < 1:
        return Err('quantity must be positive')
    return Ok(quantity)

# `try expr` short-circuits on `Err` and unwraps `Ok`.
fn with_spare(quantity: int32) -> Result[int32, string]:
    let valid = try validate_quantity(quantity)
    if valid == 2147483647:
        return Err('no room for a spare item')
    return Ok(valid + 1)

fn quantity_or_zero(quantity: int32) -> Result[int32, string]:
    try:
        return Ok(try validate_quantity(quantity))
    catch Err(error):
        return Ok(0)
    finally:
        print('finished')

fn show_quantity(result: Result[int32, string]) -> None:
    match result:
        Ok(value) => print(`quantity: {value}`)
        Err(error) => print(`error: {error}`)
        _ => print('Unexpected quantity result')
    return None

# In a `match` or a ternary, `Ok(1)` takes the error type of the other arms.
fn quantity_or_one(quantity: int32) -> Result[int32, string]:
    let found = quantity == 0 ? Ok(1) : validate_quantity(quantity)
    return found

fn main() -> None:
    show_quantity(with_spare(2))
    show_quantity(with_spare(0))
    show_quantity(with_spare(2147483647))
    show_quantity(quantity_or_zero(2))
    show_quantity(quantity_or_zero(0))
    show_quantity(quantity_or_one(0))
