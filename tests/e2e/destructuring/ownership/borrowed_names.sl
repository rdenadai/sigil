# The names of a destructuring borrow from its value, which is released after they are bound (#888).
record Box:
    text: string

fn text() -> string:
    return `hello {42}`

fn pair() -> tuple[string, string]:
    return (`a {1}`, `b {2}`)

fn optional() -> Option[string]:
    return `option {3}`

fn walrus() -> None:
    let x = text()
    let y = x
    let (z) = (y := x)
    print(z, x, y)

fn several_names() -> None:
    let x = text()
    let y = x
    let w = x
    let (a, b) = (y := x, w := y)
    print(a, b, y, w)

fn records() -> None:
    let x = Box { text: text() }
    let y = x
    let (z) = (y := x)
    let (made) = Box { text: text() }
    print(z.text, made.text, x.text)

fn lists() -> None:
    let x = [text()]
    let y = x
    let (z) = (y := x)
    let (made) = [text()]
    print(z, made, x)

fn computed(first: bool) -> None:
    let (called) = text()
    let (chosen) = first ? `left {1}` : `right {2}`
    let (matched) = match first:
        true => `yes {1}`
        _ => `no {2}`
    let (wrapped) = optional()
    print(called, chosen, matched, wrapped)

fn tuple_values() -> None:
    let (whole) = pair()
    let (a, b) = whole
    let (c, d) = pair()
    print(a, b, c, d)

fn assignments() -> None:
    let x = text()
    let y = x
    let z = x
    (z) := (y := x)
    print(z, x, y)
    (z) := text()
    print(z)

fn loops() -> None:
    for ((name), _) in [(`loop {4}`, 4)]:
        print(name)

fn main() -> None:
    walrus()
    several_names()
    records()
    lists()
    computed(true)
    tuple_values()
    assignments()
    loops()
