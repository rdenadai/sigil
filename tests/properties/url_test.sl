# Facts about std.formats.url that hold for every text. `tests/e2e/properties` runs this file.

import std.formats.url as url
from std.language.testing import Draw
from std.formats.url import Url, UrlError

fn part() -> string & {Draw}:
    let pieces = ['a', 'B', '/', '?', '#', '&', '=', '+', '%', '%41', ':', '@', '.', '..', ' ', 'é', '\n', '\u{0}', '[', '\\']
    let text = ''
    for _ in 0..perform Draw.choice(5):
        text := `{text}{pieces.get(perform Draw.choice(20))}`
    return text

fn some_url() -> Url & {Draw}:
    let made = Url()
    made.scheme := ['https', 'file', 'x'].get(perform Draw.choice(3))
    made.host := ['', 'example.com', '::1'].get(perform Draw.choice(3))
    if made.scheme == 'https' and made.host == '':
        made.host := 'h'
    made.user := part()
    made.port := perform Draw.int32(1, 65535)
    made.path := part()
    made.fragment := part()
    for _ in 0..perform Draw.choice(4):
        made.query.add(part(), part())
    return made

# An error gives an empty URL, which no test expects.
fn found_in(result: Result[Url, UrlError]) -> Url:
    return match result:
        Ok(found) => found
        Err(_) => Url()

test 'a text that was encoded decodes to the same'(text: string from part()):
    assert url.decode(url.encode(text)) == Ok(text)

test 'a query that was written reads back equal'(made: Url from some_url()):
    let same = match url.parse_query(url.query(made.query)):
        Ok(found) => found == made.query
        Err(_) => false
    assert same

test 'what to_string wrote is a URL with the same text'(made: Url from some_url()):
    let found = found_in(url.parse(made.to_string()))
    assert_eq(found.to_string(), made.to_string())
    assert_eq(found.host, made.host)
    assert_eq(found.fragment, made.fragment)
    assert found.query == made.query

test 'a link to the same page is the page without its fragment'(made: Url from some_url()):
    let found = found_in(made.join(''))
    assert_eq(found.path, made.path)
    assert_eq(found.fragment, '')
    assert found.query == made.query and found.host == made.host
