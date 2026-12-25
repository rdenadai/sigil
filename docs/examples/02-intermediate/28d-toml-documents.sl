# Read a TOML document as a map or as a record, change it, and write it.

import std.formats.toml as toml
from std.formats.json import FromJson, Json, ToJson

@derive(FromJson, ToJson)
record User:
    name: string
    admin: bool = false

@derive(FromJson, ToJson)
record Server:
    port: int32
    hosts: list[string]

@derive(FromJson, ToJson)
record Config:
    title: string
    server: Server
    user: list[User]
    note: Option[string]

fn port_of(config: map[string, Json]) -> Json:
    return match config.get('server'):
        server: map[string, Json] => server.get('port', 80)
        _ => 80

pure fn port_in(text: string) -> int64:
    return match toml.parse_as[Server](text):
        Ok(server) => server.port
        Err(_) => 0

fn show(text: string) -> None:
    match toml.parse_as[Config](text):
        Ok(config) => print(config)
        Err(error) => print(error.message)

fn document() -> string:
    return '\n'.join([
        'title = "Shop"   # The name of the service',
        'started = 2026-12-24',
        '[server]',
        'port = 8_080',
        'hosts = ["a.example", "b.example"]',
        '[[user]]',
        'name = "Ana"',
        '[[user]]',
        'name = "Caio"',
        'admin = true',
    ])

fn main() -> Result[None, Error]:
    let fields = try toml.parse(document())
    print(fields.get('title'))
    print(fields.get('started'))
    print(port_of(fields))

    let config = try toml.parse_as[Config](document())
    print(config.user)
    print(try toml.dump(config))

    # A field that is None is left out.
    print(try toml.dump({'limits': [1, 0.5], 'note': None, 'log': {'level': 'info'}}))

    # The compiler can read a document that the program contains.
    print(comptime port_in('port = 0x50\nhosts = []'))

    show('title = "Shop" "x"')
    show('title = "Shop"\ntitle = "Bar"')
    show('title = "Shop"\nserver.port = 1\nserver.hosts = ["a", 2]')
    return Ok(None)
