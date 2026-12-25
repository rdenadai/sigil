# UUIDs: names for rows and requests that no other program gives

import std.formats.uuid as uuid
from std.formats.uuid import Uuid, UuidError

# The compiler checks the text.
const SHOP: Uuid = '0b0c9b1e-6f0a-4f3b-8a53-1d4f0f8c2a77'

record User:
    id: Uuid
    name: string

fn describe(found: Result[Uuid, UuidError]) -> string:
    return match found:
        Ok(id) => id
        Err(error) => error.message

fn main() -> Result[None, Error]:
    # `v7` begins with the time, so a newer one is larger. This suits the rows of a database.
    let ana = User { id: uuid.v7(), name: 'Ana' }
    let bia = User { id: uuid.v7(), name: 'Bia' }
    print(ana.id < bia.id)
    print(uuid.version(ana.id))

    # `v4` is only random. It does not show when it was made.
    print(uuid.v4() == uuid.v4())

    # An `Uuid` is a `string`, so it is a key as any other.
    let users: map[Uuid, User] = {ana.id: ana, bia.id: bia}
    print(users.get(bia.id, ana).name)

    # `v5` gives everybody the same one for the same name.
    print(uuid.v5(uuid.URL, 'https://example.com'))
    print(uuid.v5(SHOP, 'order 42') == uuid.v5(SHOP, 'order 42'))

    # A text of another program goes through `parse`.
    print(describe(uuid.parse('{550E8400-E29B-41D4-A716-446655440000}')))
    print(describe(uuid.parse('urn:uuid:550e8400-e29b-41d4-a716-446655440000')))
    print(describe(uuid.parse('550e8400e29b41d4a716446655440000')))
    print(describe(uuid.parse('550e8400-e29b-41d4-a716')))
    print(describe(uuid.parse('550e8400-e29b-41d4-a716-44665544000g')))

    # The 16 bytes, for a file or a database
    let data = uuid.to_bytes(uuid.DNS)
    print(data.len())
    print((try uuid.from_bytes(data)) == uuid.DNS)
    return Ok(None)
