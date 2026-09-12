# Effects

effect IO:
    fn read(prompt: string) -> string
    fn write(text: string) -> none

fn greet() & {IO}:
    let name: string = perform IO.read('name?')
    perform IO.write('hello, {name}')

fn main() -> none:
    # A handler intercepts each effect operation.
    let result: string = handle greet():
        effect IO.read(p) => 'mocked'
        effect IO.write(text) => none
    print(result)
