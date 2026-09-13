# Records

# Records are immutable structural data with named fields.
record Person:
    name: string
    age: int32 = 0
    active: bool = true

fn main() -> None:
    # Named construction with defaults for omitted fields.
    let p: Person = Person { name: 'Ana', age: 30 }
    let q: Person = Person { name: 'Bia' }

    # Open row type for parameter declarations.
    fn greet(person: { name: string, age: int32, ... }) -> string:
        return 'Hello {person.name}'
