#!/usr/bin/env sigil
# A script without `main`: its top-level statements run from top to bottom.

fn greeting(name: string) -> string:
    return `Hello, {name}!`

let names = ['Ana', 'Bia']
names.append('Caio')
print(greeting(names.get(0)))

# Only declarations, assignments, and calls can stand here. A loop goes in a function.
fn greet_all(names: list[string]) -> None:
    for name in names:
        print(greeting(name))

greet_all(names)
