# `std.formats.url`: URLs

**Status: implemented.**

`std.formats.url` takes a URL apart, changes its parts, and writes it again. A name with `&` or `é`
in it then arrives as that name.

```sigil
import std.formats.url as url

fn main() -> Result[None, Error]:
    let page = try url.parse('https://example.com/search?tag=sigil&tag=new#top')
    print(page.host)                               # example.com
    print(page.query.get_all('tag'))               # [sigil, new]
    page.query.set('name', 'Ana & Bia')
    print(page)     # https://example.com/search?tag=sigil&tag=new&name=Ana%20%26%20Bia#top
    return Ok(None)
```

Run [`30-urls.sl`](../../../examples/02-intermediate/30-urls.sl) for a complete program.

## Functions

```text
fn parse(text: string) -> Result[Url, UrlError]
fn encode(text: string) -> string
fn decode(text: string) -> Result[string, UrlError]
fn query(values: Union[MultiMap[string, string], map[string, string]]) -> string
fn parse_query(text: string) -> Result[MultiMap[string, string], UrlError]
```

- `encode` writes a text as **one part** of a path or a query: `a/b é` becomes `a%2Fb%20%C3%A9`.
  Do not give it a whole URL. `decode` is the way back.
- `query` writes `a=1&b=2`, and `parse_query` reads it. It is also what a form sends.
- `encode` and `decode` are [`pure`](../../04-expert/12-pure-functions.md).

## `Url`

| Field | Type | |
|---|---|---|
| `scheme` | `string` | in lower case |
| `user`, `password` | `string` | decoded, or empty |
| `host` | `string` | in lower case, and an IPv6 address without its brackets |
| `port` | `int32` | that of the scheme when the text has none: `http`, `https`, `ws`, `wss`, and `ftp`. 0 for others |
| `path` | `string` | **as in the text**, because `a%2Fb` is one part and `a/b` are two |
| `query` | [`MultiMap[string, string]`](../data/collections.md#multimap) | decoded |
| `fragment` | `string` | decoded |

All of them can change. `to_string`, which `print` and templates use, writes the escapes that the
fields need.

```text
fn to_string() -> string
fn parts() -> list[string]
fn join(reference: string) -> Result[Url, UrlError]
```

- `to_string` has `***` in the place of the password.
- `parts` gives the parts of the path, decoded, without the empty ones.
- `join` gives what a link on this page means:

```sigil
print(try page.join('../help'))      # https://example.com/help
print(try page.join('?page=2'))      # https://example.com/search?page=2
```

**The text does not have the password**, because URLs end up in logs. Use the field when a program
needs it.

## Rules

- `parse` wants a whole URL: `example.com` is an error, and `http` needs a host. It follows
  RFC 3986 and corrects nothing. A space, a letter such as `é`, a `%` without two digits, or a
  wrong port is an error with a place.
- A host has ASCII letters. For others, write its `xn--` form.
- In a query, `+` is a space, and so is `%20`, which `to_string` writes.
- The values of one name stay together: `a=1&b=2&a=3` is written as `a=1&a=3&b=2`. A name without
  `=` has an empty value, and is written with it: `?q` as `?q=`.
- The text leaves out a port that the scheme has anyway, and an empty query or fragment.
- `parts` shows bytes that are no UTF-8 as `U+FFFD`. In the other fields they are an error.
- A part of a path can be `..` or have a `/`, when the text has `%2E%2E` or `%2F`. Check it before
  you use it as the name of a file.

## `UrlError`

A record with a `message: string` and a `position: int64`, which counts characters from 0:

```text
expected %20 in the place of a space at position 22
```

`main` can return it as an `Error`, as in the first example.

[Standard library](../README.md)

Designed in: [SEP-081: URLs](../../../proposals/081-urls.md).
