module std.files.digest

import std.formats.encoding as encoding
import std.files.fs as fs
from std.files.io import IoError

const MD5: int32 = 0
const SHA1: int32 = 1
const SHA256: int32 = 2
const SHA512: int32 = 3

const PIECE: int32 = 65536

# How much work a new password takes: 64 MB of memory, and about a quarter of a second
const COST: int32 = 16
const BLOCK: int32 = 8
const LANES: int32 = 2

pure fn bytes_of(data: Union[string, list[byte]]) -> list[byte]:
    return match data:
        text: string => encoding.utf8(text)
        bytes: list[byte] => bytes

export pure fn sha256(data: Union[string, list[byte]]) -> list[byte]:
    return digest_of(SHA256, bytes_of(data))

export pure fn sha512(data: Union[string, list[byte]]) -> list[byte]:
    return digest_of(SHA512, bytes_of(data))

# Everybody can make another text with the same digest. Only for protocols that ask for it.
export pure fn old_sha1(data: Union[string, list[byte]]) -> list[byte]:
    return digest_of(SHA1, bytes_of(data))

# As `old_sha1`
export pure fn old_md5(data: Union[string, list[byte]]) -> list[byte]:
    return digest_of(MD5, bytes_of(data))

# Finds an accident, and no attack.
export pure fn crc32(data: Union[string, list[byte]]) -> int64:
    return checksum(bytes_of(data))

# Only somebody with the key can make it. Compare it with `same`.
export pure fn hmac_sha256(key: Union[string, list[byte]], data: Union[string, list[byte]]) -> list[byte]:
    return signed(bytes_of(key), bytes_of(data))

# Takes the same time wherever the two differ, so that the time gives no hint.
export pure fn same(a: Union[string, list[byte]], b: Union[string, list[byte]]) -> bool:
    return equal_bytes(bytes_of(a), bytes_of(b))

class Pieces:
    state: State = state_new(MD5)
    finished: bool = false

    fn new(kind: int32):
        self.state := state_new(kind)

    pub fn add(self, data: Union[string, list[byte]]) -> None:
        requires not self.finished
        state_add(self.state, bytes_of(data))

    pub fn finish(self) -> list[byte]:
        requires not self.finished
        self.finished := true
        return state_finish(self.state)

# Data that arrives in pieces
export class Sha256(Pieces):
    fn new():
        super(SHA256)

export class Sha512(Pieces):
    fn new():
        super(SHA512)

export fn sha256_file(path: string) -> Result[list[byte], IoError]:
    return file_digest(path, Sha256())

export fn sha512_file(path: string) -> Result[list[byte], IoError]:
    return file_digest(path, Sha512())

fn file_digest(path: string, sum: Pieces) -> Result[list[byte], IoError]:
    let file = try fs.open(path)
    let piece = try file.read(PIECE)
    loop piece is not None:
        sum.add(piece)
        piece := try file.read(PIECE)
    return Ok(sum.finish())

# A stored password in its parts
record Stored:
    cost: int32  # The steps are 2 to the power of it.
    block: int32
    lanes: int32
    salt: list[byte]
    key: list[byte]

# The text for a database. It has its settings and random bytes inside, so each call gives another one.
export fn hash_password(text: string) -> string:
    let salt = new_salt()
    let key = scrypt(encoding.utf8(text), salt, COST, BLOCK, LANES)
    return `$scrypt$ln={COST},r={BLOCK},p={LANES}${unpadded(salt)}${unpadded(key)}`

# Whether `stored` is from `hash_password` with the same text. Any other text gives `false`.
export fn check_password(text: string, stored: string) -> bool:
    return match read_stored(stored):
        found: Stored => equal_bytes(key_of(text, found), found.key)
        None => false

fn key_of(text: string, stored: Stored) -> list[byte]:
    return scrypt(encoding.utf8(text), stored.salt, stored.cost, stored.block, stored.lanes)

fn read_stored(text: string) -> Option[Stored]:
    let parts = text.split('$')
    if parts.len() != 5 or parts.get(0) != '' or parts.get(1) != 'scrypt':
        return None
    let settings = parts.get(2).split(',')
    if settings.len() != 3:
        return None
    let cost = setting(settings.get(0), 'ln')
    let block = setting(settings.get(1), 'r')
    let lanes = setting(settings.get(2), 'p')
    # At most 1 GB, so that a broken text cannot take all the memory
    if not (1 <= cost <= 20 and 1 <= block <= 8 and 1 <= lanes <= 16 and cost < 16 * block):
        return None
    let salt = padded(parts.get(3))
    let key = padded(parts.get(4))
    if salt.len() < 8 or key.len() != 32:
        return None
    return Stored { cost: cost, block: block, lanes: lanes, salt: salt, key: key }

# 0 for a wrong one
pure fn setting(text: string, name: string) -> int32:
    let parts = text.split('=')
    if parts.len() != 2 or parts.get(0) != name:
        return 0
    return match int32.parse(parts.get(1)):
        Ok(value) => value
        Err(_) => 0

# base64 without the `=` at the end, as other programs write these texts
pure fn unpadded(data: list[byte]) -> string:
    return encoding.base64(data).split('=').get(0)

# [] for a wrong one
pure fn padded(text: string) -> list[byte]:
    return match encoding.from_base64(`{text}{'='.repeat((4 - text.len() % 4) % 4)}`):
        Ok(data) => data
        Err(_) => []
