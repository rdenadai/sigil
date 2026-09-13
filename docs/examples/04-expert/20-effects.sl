# Effects

effect IO:
    fn read(prompt: string) -> string
    fn write(text: string) -> None

fn greet() -> None & {IO}:
    let name: string = perform IO.read('name?')
    perform IO.write(`hello, {name}`)

fn fail() -> string & {IO}:
    perform IO.read('unused')
    return 'unreachable'

fn main() -> None:
    # A handler intercepts each effect operation.
    handle greet():
        effect IO.read(prompt) => resume 'mocked'
        effect IO.write(text) => resume None

    # `abort` exits the handled computation with a compatible return value.
    handle fail():
        effect IO.read(prompt) => abort 'fallback'
