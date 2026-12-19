# Row types

# A row type lists the fields a function needs. Any record with those
# fields satisfies it; `...` allows extra fields.
record Person:
    name: string
    age: int32

record Pet:
    name: string

record Account:
    name: string
    balance: int64

fn greet(value: { name: string, ... }) -> string:
    return `Hello {value.name}`

# A closed row accepts only records with exactly these fields.
fn pet_name(value: { name: string }) -> string:
    return value.name

# A row tail `...R` keeps the caller's record type.
fn announce[R: row](value: { name: string, ...R }) -> { name: string, ...R }:
    print(`Next: {value.name}`)
    return value

fn names(items: list[{ name: string, ... }]) -> string:
    let text: string = ''
    for item in items:
        text := `{text}<{item.name}>`
    return text

fn main() -> None:
    let ana = Person { name: 'Ana', age: 30 }
    print(greet(ana))
    print(greet(Account { name: 'Bia', balance: 100 }))
    print(pet_name(Pet { name: 'Rex' }))

    let same: Person = announce(ana)
    print(same.age)

    print(names([ana, Pet { name: 'Rex' }]))

    let first: { name: string, ... } = ana
    let second: { name: string, ... } = Person { name: 'Ana', age: 30 }
    let other: { name: string, ... } = Pet { name: 'Ana' }
    print(first == second)
    print(first == other)
