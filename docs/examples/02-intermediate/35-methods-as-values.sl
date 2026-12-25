# A method without parentheses is a function that remembers its object.

effect Log:
    fn log(text: string) -> None:
        ...

protocol Named:
    fn name(self) -> string:
        ...

class Tool:
    pub fn name(self) -> string:
        return 'tool'

class Hammer(Tool):
    pub override fn name(self) -> string:
        return 'hammer'

class Users:
    names: list[string]

    fn new(names: list[string]):
        self.names = names

    pub fn show(self, before: string) -> string:
        return `{before}{', '.join(self.names)}`

    pub static fn double(value: int32) -> int32:
        return 2 * value

    pub fn log_count(self, start: int32) -> int32 & {Log}:
        perform Log.log(`add {start}`)
        return start + 5

    pub async fn load(self, id: int32) -> string:
        return `later: {id}`

class Box[T]:
    pub item: T

    fn new(item: T):
        self.item = item

    pub fn pair[U](self, other: U) -> tuple[T, U]:
        return (self.item, other)

fn run(answer: Callable[string, string], before: string) -> string:
    return answer(before)

fn name_of(thing: Named) -> Callable[string]:
    return thing.name

fn count(step: Callable[int32, int32] & {Log}) -> int32 & {Log}:
    return step(1)

async fn answer(handler: Callable[int32, Task[string]]) -> string:
    return await handler(4)

async fn main() -> Result[None, Error]:
    let users = Users(['Ana', 'Bia'])
    let show = users.show
    users := Users([])
    # The object is the one of the moment when the value was made.
    print(show(''))
    print(run(Users(['Ana', 'Bia']).show, 'Users: '))

    # The method of the real class runs.
    let hammer: Tool = Hammer()
    let name = name_of(hammer)
    print(name())

    # Static methods, and those of the types of the language
    for value in [1, 2] |> transform(Users.double):
        print(value)
    for line in [['a', 'b'], ['c']] |> transform(','.join):
        print(line)
    let parse = int32.parse
    print(parse('41'))
    let letters: list[string] = []
    try ['q', 'w'] |> each(letters.append)
    print(letters)

    # Type parameters, effects, and async stay with the method.
    let box = Box(5)
    let pair = box.pair[bool]
    print(pair(true))
    let total = handle count(users.log_count):
        effect Log.log(text) => resume print(text)
    print(total)
    print(await answer(users.load))
    return Ok(None)
