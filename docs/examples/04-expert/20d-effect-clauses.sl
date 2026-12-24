# A handler clause holds the statements of any function, with `resume` as one more operation.

effect Lines:
    fn next(prompt: string) -> string:
        ...

effect Audit:
    fn note(text: string) -> None:
        ...

fn parse(text: string) -> Result[string, string]:
    if text == '':
        return Err('empty line')
    return Ok(text)

fn greet() -> Result[string, string] & {Lines}:
    # A local function keeps `mark` while `greet` waits for a line.
    let mark: string = '!'
    fn decorate(text: string) -> string:
        return `{text}{mark}`
    let name: string = perform Lines.next('name')
    let place: string = perform Lines.next('place')
    return Ok(decorate(`{name} from {place}`))

fn answer(lines: list[string]) -> Result[string, string] & {Audit}:
    let at: int32 = 0
    return handle greet():
        effect Lines.next(prompt):
            # Skip the lines that do not parse; `at` belongs to the function, so each run of the clause goes on.
            for i in at..int32(lines.len()):
                at := i + 1
                try:
                    return resume (try parse(lines.get(i)))
                catch error:
                    perform Audit.note(`{prompt}: {error}`)
                    continue
            return abort Err(`no {prompt}`)

# The result of a `handle` converts to the type that receives it, here from `string` to `Option[string]`.
fn first() -> Option[string]:
    return handle place_name():
        effect Lines.next(prompt) => resume `the {prompt}`

fn place_name() -> string & {Lines}:
    return perform Lines.next('place')

fn main() -> None:
    print(first() ?? 'nowhere')
    for lines in [['', 'Ada', '', 'London'], ['Ada', '']]:
        let result: Result[string, string] = handle answer(lines):
            effect Audit.note(text):
                print(text)
                return resume None
        match result:
            Ok(text) => print(text)
            Err(error) => print(error)
