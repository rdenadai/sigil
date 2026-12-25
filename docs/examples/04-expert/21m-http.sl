# A server and a client of HTTP in one program. The server keeps a list of users,
# and the client adds one and reads them.
import std.network.http as http
import std.network.net as net
from std.network.http import Client, Request, Response
from std.formats.json import FromJson, ToJson

@derive(FromJson, ToJson)
record User:
    name: string
    age: int32

# A handler is any function from a Request to a Response, so a method can be one, too.
class Users:
    users: list[User] = [User { name: 'Bia', age: 30 }]

    pub async fn answer(self, request: Request) -> Result[Response, Error]:
        if request.path() == '/users' and request.method == 'POST':
            # An error here is the answer 400, or 413 for a body that is too long.
            let user = try await request.json_as[User]()
            self.users.append(user)
            return Ok(try http.json(user, status=201))
        if request.path() == '/users':
            # `parse` gives an Err for a wrong text. `int64(text)` would end the program, for any client to use.
            let limit = match int64.parse(request.url.query.get('limit', '10')):
                Ok(number) => number
                Err(_) => 10
            let found: list[User] = []
            for user in self.users:
                if found.len() < limit:
                    found.append(user)
            return Ok(try http.json(found))
        if request.path() == '/':
            return Ok(http.redirect('/users'))
        return Ok(http.text('not found', status=404))

# The body comes piece by piece, so a program can send more than its memory holds.
fn countdown(start: int32) -> Response:
    let left = [start]
    async fn next() -> Result[Option[list[byte]], Error]:
        if left.get(0) == 0:
            return Ok(None)
        left.set(0, left.get(0) - 1)
        return Ok([byte(48 + left.get(0))])
    return http.stream(next, headers={'content-type': 'text/plain'})

async fn talk(base: string) -> Result[None, Error]:
    # One Client for many requests: it keeps the connection open.
    let api = Client(base=base, headers={'x-team': 'blue'})
    let made = try await api.post('users', json={'name': 'Ana', 'age': 41})
    print(`{made.status} {try await made.text()}`)

    let users = try await (try await api.get('users', query={'limit': '5'})).json_as[list[User]]()
    for user in users:
        print(`{user.name} is {user.age}`)

    # A status is an answer, and only `ok()` says whether it is a good one.
    let wrong = try await api.post('users', text='{"name": 1}')
    print(`{wrong.status} {wrong.ok()}`)
    print((try await api.get('nowhere')).status)

    # `url` is where the answer came from.
    let moved = try await api.get('/')
    print(moved.url.path)

    # Without an answer there is an error, and its reason is a value.
    match await http.get('ftp://example.com/'):
        Ok(_) => print('an answer')
        Err(error) => print(error.reason)
    return Ok(None)

async fn main() -> Result[None, Error]:
    let users = Users()

    # A test needs no network: a Request can be made by hand.
    let answer = try await users.answer(Request('GET', '/users'))
    print(try await answer.text())
    print(try await countdown(3).text())

    # `http.serve(answer, port=8080)` listens until SIGTERM or Ctrl+C. This program stops by itself.
    let listener = try await net.listen('127.0.0.1', 0)
    let serving = spawn(http.serve_on(users.answer, listener))
    try await talk(`http://127.0.0.1:{net.port(listener)}/`)
    net.stop(listener)
    try await serving
    print('stopped')
    return Ok(None)
