"""Native behaviour of `std.formats.encoding`, compared with Python, in a plain build and under AddressSanitizer.

Coverage program: docs/examples/02-intermediate/27-encodings.sl.
"""

from __future__ import annotations

import base64
import re
from itertools import product
from pathlib import Path

import pytest

from tests.e2e.native_harness import E2E_SKIP, run_asan, run_program

pytestmark = [pytest.mark.e2e, E2E_SKIP]

HEADER = "import std.formats.encoding as encoding\nfrom std.formats.encoding import EncodingError\n\n"
SHOW = """fn show(found: Result[list[byte], EncodingError]) -> None:
    match found:
        Ok(data) => print(`ok {encoding.hex(data)}`)
        Err(error) => print(error.position)

"""
ALPHABETS = {
    "from_hex": "0123456789abcdefABCDEF",
    "from_base64": "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/",
    "from_base64_url": "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_",
}
ACCEPTED = {
    "from_hex": "(DD)*",
    "from_base64": "(D{4})*(D{2}==|D{3}=)?",
    "from_base64_url": "(D{4})*(D{2}(==)?|D{3}=?)?",
}
ENDINGS = ["", *("".join(end) for size in (1, 2, 3) for end in product("0=", repeat=size))]


def accepts(reader: str, text: str) -> bool:
    return re.fullmatch(ACCEPTED[reader].replace("D", f"[{re.escape(ALPHABETS[reader])}]"), text) is not None


def model(reader: str, text: str) -> str:
    """What `show` prints for a text."""
    if not accepts(reader, text):
        for position in range(len(text)):
            if not any(accepts(reader, text[: position + 1] + end) for end in ENDINGS):
                return str(position)
        return str(len(text))
    if reader == "from_hex":
        return f"ok {text.lower()}"
    digits = text.rstrip("=")
    data = base64.b64decode(digits + "=" * (-len(digits) % 4), altchars=ALPHABETS[reader][-2:].encode())
    same = base64.b64encode(data, altchars=ALPHABETS[reader][-2:].encode()).decode().rstrip("=") == digits
    return f"ok {data.hex()}" if same else str(len(digits) - 1)


def literal(text: str) -> str:
    return "'" + text.replace("\\", "\\\\").replace("'", "\\'").replace("\n", "\\n") + "'"


def reads(reader: str, texts: list[str]) -> tuple[str, str]:
    """A function that reads the texts, and what it prints."""
    listed = ", ".join(map(literal, texts))
    code = f"fn use_{reader}() -> None:\n    for text in [{listed}]:\n        show(encoding.{reader}(text))\n\n"
    return code, "".join(f"{model(reader, text)}\n" for text in texts)


# RFC 4648, section 10
VECTORS = {
    "": ("", ""),
    "f": ("66", "Zg=="),
    "fo": ("666f", "Zm8="),
    "foo": ("666f6f", "Zm9v"),
    "foob": ("666f6f62", "Zm9vYg=="),
    "fooba": ("666f6f6261", "Zm9vYmE="),
    "foobar": ("666f6f626172", "Zm9vYmFy"),
}


@pytest.mark.parametrize("optimize", [False, True])
def test_the_vectors_of_the_standard(tmp_path: Path, optimize: bool) -> None:
    lines, expected = [], ""
    for text, (hex_text, base64_text) in VECTORS.items():
        data = "[" + ", ".join(f"byte({value})" for value in text.encode()) + "]"
        for call in (
            f"print(encoding.hex({data}))",
            f"print(encoding.base64({data}))",
            f"print(encoding.base64_url({data}))",
            f"show(encoding.from_hex('{hex_text.upper()}'))",
            f"show(encoding.from_base64('{base64_text}'))",
            f"show(encoding.from_base64_url('{base64_text}'))",
            f"show(encoding.from_base64_url('{base64_text.rstrip('=')}'))",
        ):
            lines.append(f"    {call}\n")
        url = base64_text.rstrip("=")
        expected += f"{hex_text}\n{base64_text}\n{url}\n" + f"ok {hex_text}\n" * 4
    result = run_program(tmp_path, f"{HEADER}{SHOW}fn main() -> None:\n{''.join(lines)}", optimize=optimize)
    assert result.stdout == expected, result.stderr


def test_every_length_both_ways(tmp_path: Path) -> None:
    source = f"""{HEADER}fn same(found: Result[list[byte], EncodingError], data: list[byte]) -> bool:
    return match found:
        Ok(read) => read == data
        _ => false

fn main() -> None:
    let data: list[byte] = []
    for size in 0..66:
        for text in [encoding.hex(data), encoding.base64(data), encoding.base64_url(data)]:
            print(text)
        print(same(encoding.from_hex(encoding.hex(data)), data))
        print(same(encoding.from_base64(encoding.base64(data)), data))
        print(same(encoding.from_base64_url(encoding.base64_url(data)), data))
        data.append(byte((size * 73 + 250) % 256))
"""
    expected, data = "", b""
    for size in range(66):
        standard = base64.b64encode(data).decode()
        url = base64.urlsafe_b64encode(data).decode().rstrip("=")
        expected += f"{data.hex()}\n{standard}\n{url}\n" + "true\n" * 3
        data += bytes([(size * 73 + 250) % 256])
    run_asan(tmp_path, source, expected)


def test_every_digit_both_ways(tmp_path: Path) -> None:
    source = f"""{HEADER}{SHOW}fn main() -> None:
    for value in 0..256:
        let data = [byte(value), byte(255 - value), byte(value)]
        print(encoding.base64(data))
        print(encoding.base64_url(data))
        show(encoding.from_hex(encoding.hex(data)))
        show(encoding.from_base64(encoding.base64(data)))
        show(encoding.from_base64_url(encoding.base64_url(data)))
"""
    expected = ""
    for value in range(256):
        data = bytes([value, 255 - value, value])
        expected += f"{base64.b64encode(data).decode()}\n{base64.urlsafe_b64encode(data).decode()}\n"
        expected += f"ok {data.hex()}\n" * 3
    result = run_program(tmp_path, source)
    assert result.stdout == expected, result.stderr


@pytest.mark.parametrize(
    ("reader", "texts"),
    [
        ("from_hex", ["6f6C"]),
        ("from_base64", ["b2zDoQ==", "b2zDoeE=", "b2zD"]),
        ("from_base64_url", ["b2zDoQ==", "b2zDoeE=", "b2zDoeE", "b2zDoQ"]),
    ],
)
def test_every_damaged_character(tmp_path: Path, reader: str, texts: list[str]) -> None:
    source = f"""{HEADER}{SHOW}fn main() -> None:
    for text in [{", ".join(map(literal, texts))}]:
        for place in int64(0)..text.len():
            for other in '{"".join(f"\\u{{{code:x}}}" for code in range(256))}':
                let damaged = ''
                let at: int64 = 0
                for symbol in text:
                    damaged := at == place ? `{{damaged}}{{other}}` : `{{damaged}}{{symbol}}`
                    at += 1
                show(encoding.{reader}(damaged))
"""
    damaged = [
        text[:place] + chr(code) + text[place + 1 :]
        for text in texts
        for place in range(len(text))
        for code in range(256)
    ]
    result = run_program(tmp_path, source)
    assert result.stdout.splitlines() == [model(reader, text) for text in damaged], result.stderr


CUT = ["", "Q", "QU", "QUI", "QUI=", "QUJD", "QUJDR", "QUJDRA", "QUJDRA=", "QUJDRA=="]
TEXTS = {
    "from_hex": ["f", "0ff", "0x1f", "0f 1f", "0f:1f", "é0", "0é", "0fé", "0f\n", "=", "0f0f0"],
    "from_base64": [
        *(CUT + ["=", "==", "====", "Q=", "Q===", "QQ=Q", "QUI==", "QUJD=", "QUJD====", "QQ==QQ==", "QQ==\n"]),
        *["QUJD\nRA==", "QU JD", "é", "QUé=", "QUJDé", "b2zDoR==", "QUJ=", "+/==", "+w==", "++++", "--__", "QQ=é"],
    ],
}
TEXTS["from_base64_url"] = [*TEXTS["from_base64"], "-w", "-w==", "b2zDoR", "QUJ", "-_-_"]


def test_other_damaged_texts(tmp_path: Path) -> None:
    source, expected = f"{HEADER}{SHOW}", ""
    for reader, texts in TEXTS.items():
        code, printed = reads(reader, texts)
        source += code
        expected += printed
    run_asan(tmp_path, source + "fn main() -> None:\n" + "".join(f"    use_{reader}()\n" for reader in TEXTS), expected)


@pytest.mark.parametrize(
    ("call", "message"),
    [
        ("from_hex('0f0g')", "from_hex: expected a digit at position 3 but got 'g'"),
        ("from_hex('0f0')", "from_hex: expected a digit at position 3 but got the end"),
        ("from_hex('éa')", "from_hex: expected a digit at position 0 but got 'é'"),
        ("from_base64('QUJD\\n')", "from_base64: expected a digit at position 4 but got a new line"),
        ("from_base64('QUJD\\r\\n')", "from_base64: expected a digit at position 4 but got a new line"),
        ("from_base64('QUI')", "from_base64: expected a digit or '=' at position 3 but got the end"),
        ("from_base64('QQ=')", "from_base64: expected '=' at position 3 but got the end"),
        ("from_base64('QQ==Q')", "from_base64: expected the end at position 4 but got 'Q'"),
        ("from_base64('+-')", "from_base64: expected a digit at position 1 but got '-'"),
        ("from_base64('+/==')", "from_base64: expected a last digit without extra bits at position 1 but got '/'"),
        (
            "from_base64_url('QR')",
            "from_base64_url: expected a last digit without extra bits at position 1 but got 'R'",
        ),
        (
            "from_base64_url('Q_')",
            "from_base64_url: expected a last digit without extra bits at position 1 but got '_'",
        ),
        ("from_base64_url('Q')", "from_base64_url: expected a digit at position 1 but got the end"),
    ],
)
def test_the_message_says_what_is_wrong(tmp_path: Path, call: str, message: str) -> None:
    source = f"{HEADER}fn main() -> Result[None, Error]:\n    let data = try encoding.{call}\n    return Ok(None)\n"
    result = run_program(tmp_path, source)
    assert result.returncode == 1 and result.stderr.rstrip().endswith(message)


def utf8_model(data: bytes) -> str:
    try:
        return f"ok {data.decode()}"
    except UnicodeDecodeError as error:
        return str(error.start)


# The tables 3-8 to 3-11 of the Unicode standard, version 15.0: overlong forms, surrogates, other wrong bytes, and
# characters that are cut. Then the first and last characters of each length, and what is next to them.
MALFORMED = [
    *["C0AFE080BFF0818241", "EDA080EDBFBFEDAF41", "F4919293FF4180BF42", "E180E2F09192F1BF41"],
    *["C0AF", "E080BF", "F0818241", "EDA080", "EDBFBF", "F4919293", "FF", "80", "E180", "E2", "F09192", "F1BF"],
    *["41C3", "C3A941E282", "6FCC81F09F98", "", "00", "7F", "C280", "DFBF", "C1BF", "E0A080", "E09FBF", "ED9FBF"],
    *["EE8080", "EFBFBF", "F0908080", "F08FBFBF", "F48FBFBF", "F4908080", "F5808080", "F8888080", "EFBBBF41"],
]
SHOW_TEXT = """fn show_text(found: Result[string, EncodingError]) -> None:
    match found:
        Ok(text) => print(`ok {text}`)
        Err(error) => print(error.position)

fn bytes(text: string) -> list[byte]:
    return match encoding.from_hex(text):
        Ok(data) => data
        _ => []

"""


def test_malformed_utf8_of_the_unicode_standard(tmp_path: Path) -> None:
    source = f"""{HEADER}{SHOW_TEXT}fn main() -> None:
    for text in {MALFORMED}:
        show_text(encoding.from_utf8(bytes(text)))
"""
    run_asan(tmp_path, source, "".join(f"{utf8_model(bytes.fromhex(text))}\n" for text in MALFORMED))


def test_every_start_of_a_character(tmp_path: Path) -> None:
    second = [0x00, 0x7F, 0x80, 0x8F, 0x90, 0x9F, 0xA0, 0xBF, 0xC0, 0xFF]
    source = f"""{HEADER}{SHOW_TEXT}fn main() -> None:
    for first in 0..256:
        for second in {second}:
            let data = [byte(65), byte(first), byte(second)]
            for _ in 0..3:
                match encoding.from_utf8(data):
                    Ok(text) => print(encoding.hex(data))
                    Err(error) => print(error.position)
                data.append(byte(128))
"""
    expected = []
    for first, other, rest in product(range(256), second, range(3)):
        data = bytes([65, first, other]) + b"\x80" * rest
        expected.append(data.hex() if utf8_model(data).startswith("ok") else utf8_model(data))
    result = run_program(tmp_path, source)
    assert result.stdout.splitlines() == expected, result.stderr


@pytest.mark.parametrize("optimize", [False, True])
def test_the_message_of_from_utf8_has_the_byte(tmp_path: Path, optimize: bool) -> None:
    source = f"""{HEADER}fn main() -> Result[None, Error]:
    print(try encoding.from_utf8([byte(195), byte(169)]))
    print(try encoding.from_utf8([byte(65), byte(195)]))
    return Ok(None)
"""
    result = run_program(tmp_path, source, optimize=optimize)
    assert (result.returncode, result.stdout) == (1, "é\n")
    assert result.stderr.rstrip().endswith("from_utf8: expected a character at position 1 but got the byte 0xc3")


def test_it_works_at_compile_time(tmp_path: Path) -> None:
    source = f"""{HEADER}pure fn first(text: string) -> int64:
    return match encoding.from_base64(text):
        Ok(data) => int64(data.get(0))
        Err(error) => -error.position

pure fn wrong(data: list[byte]) -> int64:
    return match encoding.from_utf8(data):
        Ok(text) => -1
        Err(error) => error.position

const MARK = comptime encoding.hex([byte(1), byte(255)])

fn main() -> None:
    print(MARK)
    print(comptime encoding.base64([byte(251)]))
    print(comptime encoding.base64_url([byte(251)]))
    print(comptime first('+w=='))
    print(comptime first('+w='))
    print(comptime wrong([byte(65), byte(255)]))
"""
    result = run_program(tmp_path, source)
    assert result.stdout == "01ff\n+w==\n-w\n251\n-3\n1\n", result.stderr


# `utf8_len` is the size that `utf8` would have, without the list.
def test_utf8_len_counts_the_bytes_without_the_list(tmp_path: Path) -> None:
    texts = ["", "a", "é", "🦊", "  Maçã,AÇÚCAR,pão  "]
    listed = ", ".join(literal(text) for text in texts)
    source = f"{HEADER}fn main() -> None:\n    for text in [{listed}]:\n        print(`{{encoding.utf8_len(text)}} {{text.len()}} {{encoding.utf8(text).len()}}`)\n"
    expected = "".join(f"{len(text.encode())} {len(text)} {len(text.encode())}\n" for text in texts)
    result = run_program(tmp_path, source)
    assert result.stdout == expected, result.stderr
