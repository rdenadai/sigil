# `std.formats.url` takes a URL apart, changes its parts, and writes it again with the right escapes.
import std.formats.url as url

fn describe(text: string) -> string:
    return match url.parse(text):
        Ok(found) => `{found.host} on port {found.port}`
        Err(error) => error.message

fn main() -> Result[None, Error]:
    let page = try url.parse('https://example.com/search?tag=sigil&tag=new#top')
    print(page.host)
    print(page.query.get('tag'))
    print(page.query.get_all('tag'))

    # The names and the values are plain texts: the URL has the escapes.
    page.query.set('name', 'Ana & Bia')
    page.fragment := ''
    print(page)

    # What a link on the page means
    for link in ['../help', '?page=2', '//docs.example.com/a/./b']:
        print(try page.join(link))

    # One part of a path, a query, and the parts of a path
    print(url.encode('a/b é'))
    print(try url.decode('a%2Fb%20%C3%A9'))
    print(url.query({'from': 'São Paulo', 'to': 'Rio'}))
    for pair in (try url.parse_query('color=red&color=blue&size=10+cm')).to_list():
        print(`{pair.key}: {pair.value}`)
    let file = try url.parse('https://example.com/files/2026%2F12/report')
    print(file.parts())

    # A password stays out of the text, and so out of a log.
    print(try url.parse('https://ana:secret@example.com:8443/'))

    for text in ['http://[::1]:8080/', 'example.com', 'https://example.com/my file', 'http://example.com:x/']:
        print(describe(text))
    return Ok(None)
