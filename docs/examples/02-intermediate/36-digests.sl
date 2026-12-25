import std.files.digest as digest
import std.formats.encoding as encoding
import std.files.fs as fs

fn main() -> Result[None, Error]:
    # Did the data change? The same data has the same digest.
    print(encoding.hex(digest.sha256('hello')))
    let path = '/tmp/sigil-digests-example.txt'
    try fs.write_text(path, 'hello')
    print(digest.same(try digest.sha256_file(path), digest.sha256('hello')))
    try fs.remove(path)

    # Data in pieces
    let sum = digest.Sha512()
    sum.add('hel')
    sum.add('lo')
    print(digest.same(sum.finish(), digest.sha512('hello')))

    # Who sent it? Only somebody with the key can make this mark.
    let received = digest.hmac_sha256('the key', 'pay 10')
    print(digest.same(digest.hmac_sha256('the key', 'pay 10'), received))
    print(digest.same(digest.hmac_sha256('the key', 'pay 99'), received))

    # A password goes to the database only in this form.
    let stored = digest.hash_password('correct horse')
    print(digest.check_password('correct horse', stored))
    print(digest.check_password('correct house', stored))

    print(digest.crc32('hello'))
    return Ok(None)
