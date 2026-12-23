# The text of every value, and the protocols Stringable and Sized that every program has

record Point:
    x: int32
    y: int32

# A class gives its own text with `to_string`.
class Version:
    major: int32
    minor: int32

    fn new(major: int32, minor: int32):
        self.major = major
        self.minor = minor

    pub fn to_string(self) -> string:
        return `{self.major}.{self.minor}`

# Without one, its name stands for it.
class Session:
    token: string = 'secret'

class AdminSession(Session):
    user: string

    fn new(user: string):
        self.user = user

    pub fn to_string(self) -> string:
        return `admin {self.user}`

fn half(number: int32) -> Result[int32, string]:
    if number % 2 == 1:
        return Err(`{number} is odd`)
    return Ok(number // 2)

fn quoted[T: Stringable](value: T) -> string:
    return `<{value.to_string()}>`

fn describe[T: Stringable & Sized](value: T) -> string:
    return `{value} has {len(value)}`

# A parameter of the protocol itself takes an object or a record.
fn show(value: Stringable) -> string:
    return value.to_string()

fn main() -> None:
    let origin = Point { x: 0, y: 0 }
    print(origin)
    print([Version(1, 9), Version(2, 1)])
    print(Session())

    # An object shows the text of its own class, also through the base class.
    let sessions: list[Session] = [Session(), AdminSession('ana')]
    print(sessions)
    print(string(any(1, 2)))

    print(half(8))
    print(half(7))
    let missing: Option[Point] = None
    print(missing)
    print({'home': [origin]})

    let text = string((origin, Version(3, 0)))
    print(`{text} {text.len()}`)

    print(quoted(5))
    print(quoted([1.5, 2.5]))
    print(quoted(Version(4, 2)))
    print(describe('abc'))
    print(describe({1, 2}))
    print(`{show(origin)} {show(Session())}`)
