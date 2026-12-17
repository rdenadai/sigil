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

    fn greet(person: Person) -> string:
        return person.name

    print(`{greet(p)}: {p.age}`)
    print(`{greet(q)}: {q.age}`)
    print(q == Person { name: 'Bia', age: 0, active: true })
