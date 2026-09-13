# Decorators

# A single decorator above a function declaration.
@trace('admin')
fn process(value: int32) -> int32:
    return value

# A single decorator above a class declaration.
@component
class Service:
    name: string = 'default'

fn main() -> None:
    let p: int32 = process(1)
    print(p)
