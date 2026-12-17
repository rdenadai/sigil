# Supply a fixed answer to a greeting without reading from the terminal.

effect Names:
    fn read(prompt: string) -> string:
        ...

fn greet() -> None & {Names}:
    let name = perform Names.read('name?')
    print(`Hello, {name}!`)

fn main() -> None:
    handle greet():
        effect Names.read(prompt):
            print(`Request: {prompt}`)
            return resume 'Ada'
