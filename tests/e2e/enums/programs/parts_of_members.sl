# A pattern for a member of a union, or for a record in a protocol value, covers only that.
protocol Named:
    name: string

record Dog:
    name: string

record Cat:
    name: string

fn first(value: tuple[Union[Dog, Cat], int32]) -> string:
    return match value:
        (Dog { name }, _) => `dog {name}`
        (cat: Cat, count) => `cat {cat.name} {count}`

fn named(value: Result[int32, Named]) -> string:
    return match value:
        Ok(number) => `{number}`
        Err(Dog { name }) => `dog {name}`
        Err(other) => `other {other.name}`

fn main() -> None:
    print(first((Dog { name: 'a' }, 1)))
    print(first((Cat { name: 'b' }, 2)))
    print(named(Ok(3)))
    print(named(Err(Dog { name: 'c' })))
    print(named(Err(Cat { name: 'd' })))
