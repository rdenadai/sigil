# A small web service: notes behind a password. Without a PORT, the program asks its own
# service. With `PORT=8080 PASSWORD=... ./main` it serves until SIGTERM or Ctrl+C.
import std.digest as digest
import std.encoding as encoding
import std.http as http
import std.log as log
import std.net as net
import std.settings as settings
import std.worker as worker
from pages import routes
from std.http import Client, FormData, Upload
from std.settings import Secret, Settings
from std.worker import Worker
from store import Note, open

@derive(Settings)
record Config:
    port: int32 = 0
    workers: int32 = 2
    database: string = 'notes.db'
    password: Secret = Secret('')

let config = settings.load[Config]()

# A worker cannot give back an Error, so it gives the text.
async fn work(hash: string) -> string:
    return match await serve(hash):
        Ok(_) => ''
        Err(error) => error.message

async fn serve(hash: string) -> Result[None, Error]:
    let given = try config
    let router = routes(try await open(given.database), hash)
    return Ok(try await http.serve(router.answer, port=given.port, shared=true))

async fn show(hash: string) -> Result[None, Error]:
    log.setup(level=log.Level.Error)
    let router = routes(try await open(':memory:'), hash)
    let listener = try await net.listen('127.0.0.1', 0)
    let serving = spawn(http.serve_on(router.answer, listener))
    try await talk(`http://127.0.0.1:{net.port(listener)}/`)
    net.stop(listener)
    return Ok(try await serving)

async fn talk(base: string) -> Result[None, Error]:
    let guest = Client(base=base)
    print((try await guest.get('notes')).status)
    print((try await guest.post('login', form={'password': 'horse'})).status)
    let welcome = try await guest.post('login', form={'password': 'horse battery'}, redirects=0)
    let session = welcome.cookies().get('session', '')

    let owner = Client(base=base, headers={'cookie': `session={session}`})
    for text in ['milk', 'bread']:
        let made = try await (try await owner.post('notes', json={'text': text})).json_as[Note]()
        print(`{made.id} {made.text}`)
    let upload = FormData(files={'notes': Upload('list.txt', encoding.utf8('eggs\nflour\n'))})
    print(try await (try await owner.post('load', form=upload)).text())
    for path in ['notes?limit=1', 'notes?limit=x', 'notes/2', 'notes/9', 'nowhere', 'save', 'about']:
        let answer = try await owner.get(path)
        print(`{path}: {answer.status} {(try await answer.text()).trim()}`)
    let wrong = try await owner.post('notes', json={'text': 1})
    print(`{wrong.status} {try await wrong.text()}`)
    return Ok(None)

async fn main() -> Result[None, Error]:
    let given = try config
    let password = given.port == 0 ? 'horse battery' : given.password.reveal()
    if password == '':
        log.error('a service needs a PASSWORD')
        return Ok(None)
    let hash = try await worker.join(try worker.spawn(digest.hash_password, password))
    if given.port == 0:
        return await show(hash)
    let started: list[Worker[string]] = []
    for _ in 0..given.workers:
        started.append(try worker.spawn(work, hash))
    for one in started:
        log.info('a worker ended', {'error': try await worker.join(one)})
    return Ok(None)
