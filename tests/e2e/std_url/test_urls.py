"""URLs of std.formats.url beside RFC 3986 and `urllib` of Python.

Coverage program: docs/examples/02-intermediate/30-urls.sl.
"""

import random
import re
from pathlib import Path
from urllib.parse import parse_qsl, quote, unquote, unquote_plus, urljoin, urlsplit

import pytest

from tests.e2e.native_harness import run_program, run_with_asan

SHOW = """import std.formats.url as url
from std.formats.url import Url, UrlError

fn parts(found: Url) -> string:
    let where = `{found.scheme}|{found.user}|{found.password}|{found.host}|{found.port}|{found.path}|{found.fragment}`
    return `{where}\\n{url.query(found.query)}\\n{found}`

fn show(result: Result[Url, UrlError]) -> None:
    match result:
        Ok(found) => print(parts(found))
        Err(error) => print(`error {error.position}: {error.message}\\n\\n`)

"""
PORTS = {"http": 80, "https": 443}


def _literal(text: str) -> str:
    return "'" + re.sub(r"[^ -&(-\[\]-~]", lambda found: f"\\u{{{ord(found[0]):x}}}", text) + "'"


def _program(calls: list[str]) -> str:
    """The calls in several functions, because one with all of them takes long to compile."""
    parts = [calls[at : at + 40] for at in range(0, len(calls), 40)]
    functions = [f"fn part{index}() -> None:\n" + "\n".join(part) + "\n\n" for index, part in enumerate(parts)]
    return "".join(functions) + "fn main() -> None:\n" + "".join(f"    part{index}()\n" for index in range(len(parts)))


def _query(text: str) -> str:
    """The query as std.formats.url writes it: the values of a name stay together."""
    pairs = parse_qsl(text, keep_blank_values=True)
    names = dict.fromkeys(name for name, _ in pairs)
    return "&".join(
        f"{quote(name, safe='')}={quote(value, safe='')}" for name in names for other, value in pairs if other == name
    )


def _shown(text: str) -> str:
    """What the program shows for a valid URL, from the parts that Python finds."""
    parts = urlsplit(text)
    port = parts.port or PORTS[parts.scheme]
    user, password = (unquote(part or "") for part in (parts.username, parts.password))
    fragment, query = unquote(parts.fragment), _query(parts.query)
    who = f"{quote(user, safe='')}:***@" if password else f"{quote(user, safe='')}@" if user else ""
    host = f"[{parts.hostname}]" if ":" in (parts.hostname or "") else parts.hostname
    whole = f"{parts.scheme}://{who}{host}{'' if port == PORTS[parts.scheme] else f':{port}'}{parts.path}"
    whole += f"?{query}" if query else ""
    whole += "#" + quote(fragment, safe="!$&'()*+,;=:@/?") if fragment else ""
    return f"{parts.scheme}|{user}|{password}|{parts.hostname}|{port}|{parts.path}|{fragment}\n{query}\n{whole}\n"


RFC_BASE = "http://a/b/c/d;p?q"
# RFC 3986, 5.4.1 and 5.4.2, without `g:h`, which has another scheme, and `http:g`, which has no host.
RFC_LINKS = {
    "g": "http://a/b/c/g",
    "./g": "http://a/b/c/g",
    "g/": "http://a/b/c/g/",
    "/g": "http://a/g",
    "//g": "http://g",
    "?y": "http://a/b/c/d;p?y=",
    "g?y": "http://a/b/c/g?y=",
    "#s": "http://a/b/c/d;p?q=#s",
    "g#s": "http://a/b/c/g#s",
    "g?y#s": "http://a/b/c/g?y=#s",
    ";x": "http://a/b/c/;x",
    "g;x": "http://a/b/c/g;x",
    "g;x?y#s": "http://a/b/c/g;x?y=#s",
    "": "http://a/b/c/d;p?q=",
    ".": "http://a/b/c/",
    "./": "http://a/b/c/",
    "..": "http://a/b/",
    "../": "http://a/b/",
    "../g": "http://a/b/g",
    "../..": "http://a/",
    "../../": "http://a/",
    "../../g": "http://a/g",
    "../../../g": "http://a/g",
    "../../../../g": "http://a/g",
    "/./g": "http://a/g",
    "/../g": "http://a/g",
    "g.": "http://a/b/c/g.",
    ".g": "http://a/b/c/.g",
    "g..": "http://a/b/c/g..",
    "..g": "http://a/b/c/..g",
    "./../g": "http://a/b/g",
    "./g/.": "http://a/b/c/g/",
    "g/./h": "http://a/b/c/g/h",
    "g/../h": "http://a/b/c/h",
    "g;x=1/./y": "http://a/b/c/g;x=1/y",
    "g;x=1/../y": "http://a/b/c/y",
    "g?y/./x": "http://a/b/c/g?y%2F.%2Fx=",
    "g?y/../x": "http://a/b/c/g?y%2F..%2Fx=",
    "g#s/./x": "http://a/b/c/g#s/./x",
    "g#s/../x": "http://a/b/c/g#s/../x",
}


def test_the_links_of_the_rfc(tmp_path: Path) -> None:
    cases = [(RFC_BASE, link, wanted) for link, wanted in RFC_LINKS.items()]
    cases += [
        ("http://a", "g", "http://a/g"),
        ("http://ana:x@a:81/b?q#s", "", "http://ana:***@a:81/b?q="),
        ("http://a/b", "https://c/../d", "https://c/d"),
        ("http://a/b", "g:h", "g:h"),
        ("http://a/b//c", "d//e", "http://a/b//d//e"),
        ("http://a/b//c", "../d", "http://a/b/d"),
        ("mailto:ana@a", "bia@a", "mailto:bia@a"),
        ("file:///a/b", "../c", "file:///c"),
        ("http://a/b", "http:g", "expected a host at position 5"),
        ("http://a/b", "c d", "expected %20 in the place of a space at position 1"),
    ]
    calls = [f"    link({_literal(base)}, {_literal(link)})" for base, link, _ in cases]
    source = """import std.formats.url as url
from std.formats.url import UrlError

fn joined(base: string, reference: string) -> Result[string, UrlError]:
    let page = try url.parse(base)
    return Ok((try page.join(reference)).to_string())

fn link(base: string, reference: string) -> None:
    match joined(base, reference):
        Ok(found) => print(found)
        Err(error) => print(error.message)

""" + _program(calls)
    run_with_asan(tmp_path, source, "".join(f"{wanted}\n" for _, _, wanted in cases))


UNRESERVED = r"(?:[A-Za-z0-9._~!$&'()*+,;=-]"
ESCAPE = r"%[0-9A-Fa-f]{2}"
VALID = re.compile(
    rf"https?://(?:{UNRESERVED}|{ESCAPE}|:)*@)?{UNRESERVED})+(?::(?:[0-9]+)?)?"
    rf"(?:/{UNRESERVED}|{ESCAPE}|[:@/])*)?(?:\?{UNRESERVED}|{ESCAPE}|[:@/?])*)?(?:#{UNRESERVED}|{ESCAPE}|[:@/?])*)?",
    re.IGNORECASE,
)
PIECES = ["a", "B", "7", ".", "..", "/", "/", "?", "#", "&", "=", "+", ":", "@", "%20", "%2F", "%c3%a9", ";", "~", "!"]
WRONG = [" ", "%", "%g1", "é", "[", "\\", "|", "\n", '"', "%ff"]


def _is_valid(text: str) -> bool:
    if VALID.fullmatch(text) is None:
        return False
    try:
        port = urlsplit(text).port
        parts = urlsplit(text)
        for part in (parts.username or "", parts.password or "", parts.query, parts.fragment):
            unquote_plus(part, errors="strict")
    except ValueError:
        return False
    return port != 0


def _random_texts(count: int) -> list[str]:
    choose = random.Random(20261225)
    texts = []
    for _ in range(count):
        text = "".join(choose.choices(PIECES, k=choose.randrange(9)))
        if choose.random() < 0.3:
            at = choose.randrange(len(text) + 1)
            text = text[:at] + choose.choice(WRONG) + text[at:]
        texts.append(choose.choice(["http://", "HTTPS://", "http://a", "http://a/"]) + text)
    return texts


def test_random_urls_are_read_as_python_reads_them(tmp_path: Path) -> None:
    texts = _random_texts(500)
    result = run_program(tmp_path, SHOW + _program([f"    show(url.parse({_literal(text)}))" for text in texts]))
    assert result.returncode == 0, result.stderr
    shown = result.stdout.split("\n")
    wrong = 0
    for index, text in enumerate(texts):
        found = "\n".join(shown[3 * index : 3 * index + 3]) + "\n"
        if _is_valid(text):
            assert found == _shown(text), text
        else:
            wrong += 1
            assert found.startswith("error "), text
    assert 100 < wrong < 400


def test_random_links_are_joined_as_python_joins_them(tmp_path: Path) -> None:
    choose = random.Random(20261226)
    pieces = ["a", "b", ".", "..", "/", "/", "./", "../", "?", "#", "x=1", "%2F"]
    cases = []
    while len(cases) < 300:
        base = "http://h/" + "".join(choose.choices(pieces, k=choose.randrange(6)))
        link = "".join(choose.choices(pieces, k=choose.randrange(7)))
        # Python keeps the fragment of the page for an empty link, and drops empty parts of a path. The RFC does not.
        if link and "//" not in base[7:] + " " + link and _is_valid(base) and _is_valid(urljoin(base, link)):
            cases.append((base, link))
    source = (
        SHOW
        + """fn link(base: string, reference: string) -> Result[Url, UrlError]:
    return (try url.parse(base)).join(reference)

"""
    )
    calls = [f"    show(link({_literal(base)}, {_literal(link)}))" for base, link in cases]
    result = run_program(tmp_path, source + _program(calls))
    assert result.returncode == 0, result.stderr
    shown = result.stdout.split("\n")
    for index, (base, link) in enumerate(cases):
        found = "\n".join(shown[3 * index : 3 * index + 3]) + "\n"
        assert found == _shown(urljoin(base, link)), (base, link)


@pytest.mark.parametrize("valid", [True, False])
def test_addresses(tmp_path: Path, valid: bool) -> None:
    right = [
        "[::1]",
        "[::]",
        "[1:2:3:4:5:6:7:8]",
        "[1:2:3:4:5:6:7::]",
        "[::ffff:192.0.2.1]",
        "[2001:DB8::1]:81",
        "1.2.3.4",
    ]
    wrong = ["[]", "[:]", "[1]", "[::1", "::1", "[1:2:3:4:5:6:7:8:9]", "[1::2::3]", "[:::]", "[12345::]", "[::g]"]
    wrong += [
        "[::1.2.3]",
        "[::1.2.3.256]",
        "[1.2.3.4::]",
        "[::1]x",
        "[fe80::1%25eth0]",
        "a:0",
        "a:65536",
        "a:1x",
        "a:-1",
    ]
    wrong += ["", ":80", "ana@", "é.com", "a%41"]
    texts = [f"http://{host}/" for host in (right if valid else wrong)]
    result = run_program(tmp_path, SHOW + _program([f"    show(url.parse({_literal(text)}))" for text in texts]))
    assert result.returncode == 0, result.stderr
    if valid:
        assert result.stdout == "".join(map(_shown, texts))
    else:
        assert result.stdout.count("error ") == len(texts)


def test_fields_that_a_program_sets_make_a_valid_url(tmp_path: Path) -> None:
    source = """import std.formats.url as url
from std.formats.url import Url

fn main() -> Result[None, Error]:
    let page = Url()
    page.scheme := 'https'
    page.host := 'example.com/evil'
    page.path := 'a b/50%/%41?\\r\\nHost: x'
    page.fragment := 'é#'
    page.query.add('q', '1&2')
    print(page)
    page.host := '::1'
    page.port := 444
    page.user := 'a:b@'
    page.path := '//x'
    page.query.clear()
    page.fragment := ''
    print(page)
    print((try url.parse(page.to_string())).user)
    page.host := ''
    page.scheme := 'x'
    print(page)
    print((try url.parse(page.to_string())).path)
    let other = try page.join('')
    other.query.add('a', 'b')
    print(page.query.len())
    page.path := '/a%2Fb//%ff/'
    print(page.parts())
    return Ok(None)
"""
    expected = (
        "https://example.com%2Fevil/a%20b/50%25/%41%3F%0D%0AHost:%20x?q=1%262#%C3%A9%23\n"
        "https://a%3Ab%40@[::1]:444//x\na:b@\nx:////x\n//x\n0\n[a/b, \ufffd]\n"
    )
    run_with_asan(tmp_path, source, expected)


def test_texts_that_need_escapes_and_texts_that_do_not(tmp_path: Path) -> None:
    source = """import std.formats.url as url
from std.formats.url import Url

fn main() -> Result[None, Error]:
    let page = Url()
    page.scheme := 'x'
    for path in ['/a%2Fb', '/a%2', '/a%', '/a%g0', '/é', '/a b', '']:
        page.path := path
        print(page)
    page.host := 'a:b'
    page.fragment := 'ok?/@'
    print(page)
    let base = try url.parse('http://h/a/b?q=1')
    for link in ['c', 'c/d', '', '#f', '?', '/e']:
        print(try base.join(link))
    print(url.query({'a b': '', 'c': 'é&'}))
    return Ok(None)
"""
    expected = (
        "x:/a%2Fb\nx:/a%252\nx:/a%25\nx:/a%25g0\nx:/%C3%A9\nx:/a%20b\nx:\n"
        "x://a%3Ab#ok?/@\n"
        "http://h/a/c\nhttp://h/a/c/d\nhttp://h/a/b?q=1\nhttp://h/a/b?q=1#f\nhttp://h/a/b\nhttp://h/e\n"
        "a%20b=&c=%C3%A9%26\n"
    )
    run_with_asan(tmp_path, source, expected)


def test_decode_and_parse_query(tmp_path: Path) -> None:
    source = """import std.formats.url as url

fn tell(text: string) -> None:
    match url.decode(text):
        Ok(found) => print(found)
        Err(error) => print(error.message)

fn main() -> Result[None, Error]:
    tell('a+b%20%C3%A9 é')
    tell('é%2')
    tell('é%C3x')
    tell('%')
    print((try url.parse_query('&&a=1=2&=x&b&[]=é+%2B&')).to_list())
    print((try url.parse_query('')).to_list())
    match url.parse_query('a=1&b=%zz'):
        Ok(_) => print('no error')
        Err(error) => print(error.message)
    print(url.query(try url.parse_query('a=1&b=2&a=3')))
    print(url.query({}))
    return Ok(None)
"""
    expected = (
        "a+b é é\n"
        "expected two hexadecimal digits after the % at position 1\n"
        "expected bytes that are UTF-8 at position 1\n"
        "expected two hexadecimal digits after the % at position 0\n"
        "[(a, 1=2), (, x), (b, ), ([], é +)]\n[]\n"
        "expected two hexadecimal digits after the % at position 6\n"
        "a=1&a=3&b=2\n\n"
    )
    run_with_asan(tmp_path, source, expected)
