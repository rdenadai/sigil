# `MultiMap` keeps several values for one key, such as the headers of a request.
from std.data.collections import MultiMap

fn show(title: string, headers: MultiMap[string, string]) -> None:
    print(`{title}: {len(headers)} values`)
    for header in headers.to_list():
        print(`  {header.key}: {header.value}`)

fn main() -> None:
    let headers = MultiMap[string, string]({'accept': ['text/html', 'text/plain'], 'host': ['example.com']})
    headers.add('cookie', 'theme=dark')
    headers.add('cookie', 'lang=pt')
    show('sent', headers)

    # `get` gives the first value, and `get_all` a new list with all of them.
    print(headers.get('accept'))
    print(headers.get('referer'))
    print(headers.get('referer', 'none'))
    print(headers.get_all('cookie'))
    print('host' in headers)

    # `set` leaves one value, and `remove` takes out all of them.
    headers.set('accept', 'image/png')
    print(headers.remove('cookie'))
    print(headers.remove('cookie'))
    show('changed', headers)

    let copy = headers.clone()
    copy.add('host', 'example.org')
    print(copy == headers)

    # Group the words of a list by their length.
    let words = MultiMap[int64, string]()
    for word in ['ant', 'horse', 'bee', 'tiger', 'cat']:
        words.add(len(word), word)
    print(words.get_all(3))
    print(words.get_all(5))
