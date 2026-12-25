"""Random bodies of multipart/form-data, most of them nearly right, and a small strict reader that says what they mean.

The reader follows RFC 7578 and what docs/lang/std/network/http.md refuses. It shares nothing with std.network.http, so a difference
between the two is an error of one of them.
"""

from __future__ import annotations

import re
from random import Random

MAX_PARTS = 4
MAX_PART = 300
MAX_HEAD = 8192
TOKEN = rb"[!#$%&'*+\-.^_`|~0-9A-Za-z]+"
HEADER = re.compile(rb"(" + TOKEN + rb"):([^\x00-\x08\x0a-\x1f\x7f]*)")
VALUE = re.compile(rb"([^;]*)((?:;[ \t]*" + TOKEN + rb'=(?:"(?:[^"\\]|\\.)*"|' + TOKEN + rb")[ \t]*)*)", re.DOTALL)
PARAMETER = re.compile(rb";[ \t]*(" + TOKEN + rb')=(?:"((?:[^"\\]|\\.)*)"|(' + TOKEN + rb"))", re.DOTALL)

Part = tuple[str, str | None, bytes]  # the name, the name of the file, and the content


class Refused(Exception):
    """With the status of the answer."""


def meaning_of(body: bytes, boundary: bytes) -> list[Part]:
    mark = b"--" + boundary
    # Whatever stands in front of it, a boundary at the start of a line is one.
    places = [found.start() for found in re.finditer(rb"(?:\A|(?<=\n))" + re.escape(mark), body)]
    if not places or places[0] != 0:
        raise Refused(400)
    parts: list[Part] = []
    for number, place in enumerate(places):
        rest = body[place + len(mark) :]
        if rest.startswith(b"--"):
            if rest not in (b"--", b"--\r\n"):
                raise Refused(400)
            return parts
        if not rest.startswith(b"\r\n"):
            raise Refused(400)
        if number == MAX_PARTS:
            raise Refused(413)
        end = places[number + 1] if number + 1 < len(places) else None
        parts.extend(part_of(body[place + len(mark) + 2 : end], cut=end is None))
    raise Refused(400)


def part_of(data: bytes, *, cut: bool) -> list[Part]:
    headers: dict[bytes, list[bytes]] = {}
    at = 0
    while True:
        end = data.find(b"\n", at)
        if end < 0:
            raise Refused(400)
        if end > MAX_HEAD:
            raise Refused(413)
        line, at = data[at : end + 1], end + 1
        if line == b"\r\n":
            break
        header = HEADER.fullmatch(line[:-2]) if line.endswith(b"\r\n") else None
        if header is None:
            raise Refused(400)
        headers.setdefault(header[1].lower(), []).append(header[2].strip(b" \t"))
    content = data[at:]
    if cut or not content.endswith(b"\r\n"):
        raise Refused(400)
    content = content[:-2]
    if len(content) > MAX_PART:
        raise Refused(413)
    given = headers.get(b"content-disposition", [])
    value = VALUE.fullmatch(given[0]) if len(given) == 1 else None
    if value is None or value[1].strip(b" \t").lower() != b"form-data":
        raise Refused(400)
    pairs = [(key.lower(), quoted, plain) for key, quoted, plain in PARAMETER.findall(value[2])]
    values = {key: re.sub(rb'\\(["\\])', rb"\1", quoted) or plain for key, quoted, plain in pairs}
    if len(values) != len(pairs) or not values.get(b"name") or b"filename*" in values or b"name*" in values:
        raise Refused(400)
    if headers.get(b"content-transfer-encoding", [b"binary"])[0].lower() not in (b"binary", b"8bit", b"7bit"):
        raise Refused(400)
    # Bytes in a header that are not UTF-8 are replaced, as in the headers of a request.
    name = values[b"name"].decode(errors="replace")
    if b"filename" in values:
        file_name = re.split(r"[/\\]", values[b"filename"].decode(errors="replace"))[-1]
        if not values[b"filename"] and not content:
            return []
        return [(name, "" if file_name in (".", "..") else file_name, content)]
    try:
        content.decode()
    except UnicodeDecodeError:
        raise Refused(400) from None
    return [(name, None, content)]


def random_form(random: Random, boundary: bytes) -> bytes:
    names = [b'"a"', b'"b c"', b"plain", b'"x\\"y"', b'"\xc3\xa9"', b'"a\\\\b"', b'"a;b"', b'""']
    files = [b'"x.txt"', b'"C:\\dir\\y.png"', b'"/etc/passwd"', b'"../../up"', b'".."', b'""', b"z.bin", b'"q\\"r"']
    contents = [
        b"",
        b"text",
        b"\r\n",
        b"a\r\nb",
        b"\n",
        b"\r",
        b"--",
        b"--" + boundary[:-1],
        b"\r\n--",
        b"\xff\x00",
        b"-" * 299,
    ]
    body = b""
    for _ in range(random.choice((0, 1, 1, 2, 2, 3, 4, 5))):
        lines = [b"Content-Disposition: form-data; name=" + random.choice(names)]
        if random.random() < 0.5:
            lines[0] += b"; filename=" + random.choice(files)
            lines.append(b"Content-Type: application/x-test")
        if random.random() < 0.1:
            lines.append(b"Content-Transfer-Encoding: " + random.choice((b"binary", b"8BIT", b"base64")))
        body += b"--" + boundary + b"\r\n" + b"\r\n".join(lines) + b"\r\n\r\n"
        body += b"".join(random.choice(contents) for _ in range(random.choice((1, 1, 2)))) + b"\r\n"
    return body + b"--" + boundary + b"--" + random.choice((b"", b"\r\n"))


def mutated(random: Random, body: bytes, boundary: bytes) -> bytes:
    bits = [b"\r\n", b"\n", b"\r", b"--", b"--" + boundary, b"\r\n--" + boundary, b"\n--" + boundary, b'"', b"\\", b";"]
    bits += [
        b" ",
        b"\t",
        b":",
        b"=",
        b"\x00",
        b"\xff",
        b"; name=a",
        b"; filename*=UTF-8''x",
        b"a",
        b"--" + boundary + b"--",
    ]
    bits += [b"--" + boundary + b": x\r\n", b"\r\n\r\n", b"X" * 301]
    at = random.randrange(len(body) + 1)
    if random.random() < 0.5:
        # Most of what decides stands at the ends of lines and in the headers.
        places = [found.start() for found in re.finditer(rb'[\r\n;="]', body)] or [0]
        at = random.choice(places) + random.choice((0, 1))
    what = random.random()
    if what < 0.5:
        return body[:at] + random.choice(bits) + body[at:]
    if what < 0.8:
        return body[:at] + body[at + random.choice((1, 1, 2, 5)) :]
    if what < 0.9:
        return body[:at]
    return body[:at] + random.choice(bits) + body[at + 1 :]
