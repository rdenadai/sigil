"""Native tests of std.files.digest, with Python as the other side.

Coverage program: docs/examples/02-intermediate/36-digests.sl.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import random
import zlib
from pathlib import Path

from tests.e2e.native_harness import E2E_SKIP, run_program, run_with_asan

pytestmark = E2E_SKIP

HEAD = """
import std.files.digest as digest
import std.formats.encoding as encoding
import std.files.fs as fs

"""


def main(body: str) -> str:
    lines = "\n".join(f"    {line}" if line else line for line in body.strip("\n").splitlines())
    return f"{HEAD}fn main() -> Result[None, Error]:\n{lines}\n    return Ok(None)\n"


def test_every_length_up_to_three_blocks(tmp_path: Path) -> None:
    """The mark and the length at the end need another block for some of them."""
    data = random.Random(3).randbytes(385)
    (tmp_path / "data").write_bytes(data)
    body = f"""
let all_of = try fs.read_bytes('{tmp_path}/data')
let data: list[byte] = []
for size in 0..=all_of.len():
    let mark = digest.hmac_sha256(data, all_of)
    let words = [digest.old_md5(data), digest.old_sha1(data), digest.sha256(data), digest.sha512(data), mark]
    print(`{{size}} {{digest.crc32(data)}} {{written(words)}}`)
    if size < all_of.len():
        data.append(all_of.get(size))
"""
    source = main(body).replace(
        "fn main()",
        "fn written(words: list[list[byte]]) -> string:\n    let texts: list[string] = []\n"
        "    for word in words:\n        texts.append(encoding.hex(word))\n    return ' '.join(texts)\n\nfn main()",
    )
    expected = ""
    for size in range(len(data) + 1):
        part = data[:size]
        digests = [hashlib.new(name, part).hexdigest() for name in ("md5", "sha1", "sha256", "sha512")]
        digests.append(hmac.digest(part, data, "sha256").hex())
        expected += f"{size} {zlib.crc32(part)} {' '.join(digests)}\n"
    run_with_asan(tmp_path, source, expected)


def test_pieces_and_files_give_the_same_digest(tmp_path: Path) -> None:
    data = random.Random(5).randbytes(200_001)
    path = tmp_path / "data"
    path.write_bytes(data)
    (tmp_path / "empty").touch()
    body = f"""
for size in [1, 63, 64, 65, 127, 128, 129, 5000]:
    let file = try fs.open('{path}')
    let short = digest.Sha256()
    let long = digest.Sha512()
    let piece = try file.read(size)
    loop piece is not None:
        short.add(piece ?? [])
        long.add([])
        long.add(piece ?? [])
        piece := try file.read(size)
    print(`{{encoding.hex(short.finish())}} {{encoding.hex(long.finish())}}`)
print(encoding.hex(try digest.sha256_file('{path}')))
print(encoding.hex(try digest.sha512_file('{path}')))
print(encoding.hex(try digest.sha256_file('{tmp_path}/empty')))
print(match digest.sha256_file('{tmp_path}/missing'):
    Ok(_) => 'found'
    Err(error) => `{{error.reason}}`)
"""
    short, long = hashlib.sha256(data).hexdigest(), hashlib.sha512(data).hexdigest()
    expected = f"{short} {long}\n" * 8 + f"{short}\n{long}\n{hashlib.sha256().hexdigest()}\nNotFound\n"
    run_with_asan(tmp_path, main(body), expected)


def test_same_finds_each_difference(tmp_path: Path) -> None:
    body = """
let mark = digest.sha256('x')
print(digest.same(mark, digest.sha256('x')))
let wrong = 0
for place in 0..32:
    let other = digest.sha256('x')
    other.set(place, other.get(place) == b'a' ? b'b' : b'a')
    if not digest.same(mark, other):
        wrong += 1
print(wrong)
print(digest.same('token', 'token'))
print(digest.same('token', encoding.utf8('token')))
print(digest.same('token', 'token2'))
print(digest.same('', []))
print(digest.same('', 'a'))
"""
    run_with_asan(tmp_path, main(body), "true\n32\ntrue\ntrue\nfalse\ntrue\nfalse\n")


def test_a_digest_is_known_at_compile_time(tmp_path: Path) -> None:
    source = f"{HEAD}const KNOWN: string = comptime encoding.hex(digest.sha256('a'))\n\nfn main() -> None:\n    print(KNOWN)\n"
    result = run_program(tmp_path, source)
    assert (result.stdout, result.stderr) == (f"{hashlib.sha256(b'a').hexdigest()}\n", "")


def test_nothing_follows_the_end(tmp_path: Path) -> None:
    for call in ("sum.add('b')", "sum.finish()"):
        result = run_program(tmp_path, main(f"let sum = digest.Sha256()\nsum.add('a')\nsum.finish()\n{call}\nprint(1)"))
        assert result.returncode != 0
        assert "contract violated: requires not self.finished" in result.stderr


def stored(password: bytes, *, cost: int = 4, block: int = 8, lanes: int = 1, size: int = 32) -> str:
    """What another program stores for a password."""

    def text(data: bytes) -> str:
        return base64.b64encode(data).decode().rstrip("=")

    salt = b"0123456789abcdef"
    key = hashlib.scrypt(password, salt=salt, n=1 << cost, r=block, p=lanes, maxmem=2**28, dklen=size)
    return f"$scrypt$ln={cost},r={block},p={lanes}${text(salt)}${text(key)}"


def test_passwords_of_other_programs(tmp_path: Path) -> None:
    right = {
        "a": stored(b"secret"),
        "b": stored("ação".encode(), cost=10, lanes=3),
        "c": stored(b""),
        "d": stored(b"secret", cost=15, block=1),
    }
    good = right["a"]
    wrong = [
        "", "secret", "$", good[1:], good[:-1], good + "$", good.replace("scrypt", "argon2"), good.replace("ln=4", "ln=5"),
        good.replace("ln=4", "ln=99"), good.replace("ln=4", "ln=-4"), good.replace("ln=4", "ln=x"),
        good.replace("ln=4", "4"), good.replace("r=8", "r=0"), good.replace("p=1", "p=99999999999"),
        good.replace("ln=4,r=8", "ln=16,r=1"), good.replace(",p=1", ""), good.rsplit("$", 1)[0] + "$",
        stored(b"secret", size=16), good.replace("MDEy", "!!!!"),
    ]  # fmt: skip
    checks = "".join(f"print(digest.check_password('secret', '{text}'))\n" for text in wrong)
    body = f"""
print(digest.check_password('secret', '{right["a"]}'))
print(digest.check_password('ação', '{right["b"]}'))
print(digest.check_password('', '{right["c"]}'))
print(digest.check_password('secret', '{right["d"]}'))
print(digest.check_password('Secret', '{good}'))
print(digest.check_password('secret ', '{good}'))
{checks}"""
    run_with_asan(tmp_path, main(body), "true\n" * 4 + "false\n" * (2 + len(wrong)))


def test_python_reads_a_stored_password(tmp_path: Path) -> None:
    result = run_program(tmp_path, main("for _ in 0..2:\n    print(digest.hash_password('correct horse'))"))
    assert result.returncode == 0, result.stderr
    first, second = result.stdout.split()
    assert first != second
    _, name, settings, salt, key = first.split("$")
    assert (name, settings) == ("scrypt", "ln=16,r=8,p=2")
    made = hashlib.scrypt(
        b"correct horse", salt=base64.b64decode(salt + "=="), n=2**16, r=8, p=2, maxmem=2**28, dklen=32
    )
    assert made == base64.b64decode(key + "=")
