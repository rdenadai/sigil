# A module name keeps its own reference to a value that is destructured into it (#888).
fn text() -> string:
    return `hello {42}`

let (greeting) = text()

fn main() -> None:
    print(greeting)
