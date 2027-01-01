---
sep: 081
status: implemented
proposed: 2026-12-25
approved: 2026-12-25
implemented: 2026-12-25
superseded-by:
categories: [networking, text]
depends-on: [005, 080]
related: [082]
---

# URLs

> **Status:** implemented. Answers #341. HTTP uses it (#207).

**Guide:** [`std.formats.url`](../lang/std/formats/url.md). **Example:** [`30-urls.sl`](../examples/02-intermediate/30-urls.sl).

## Motivation

A URL looks like a text, and programs build it like one. Then a name with `&` in it changes the
meaning of the request, and `é` arrives as something else.

## Proposal

```sigil
import std.formats.url as url

fn main() -> Result[None, Error]:
    let page = try url.parse('https://example.com/search?tag=sigil&tag=new#top')
    print(page.host)                               # example.com
    print(page.query.get('tag'))                   # sigil
    print(page.query.get_all('tag'))               # [sigil, new]

    page.query.set('name', 'Ana & Bia')
    page.fragment := ''
    print(page)       # https://example.com/search?tag=sigil&tag=new&name=Ana%20%26%20Bia

    print(try page.join('../help'))                # https://example.com/help
    print(url.encode('a/b é'))                     # a%2Fb%20%C3%A9
    return Ok(None)
```

| Function | Result |
|---|---|
| `parse(text)` | `Result[Url, UrlError]` |
| `encode(text)` | the text as one part of a path or a query |
| `decode(text)` | `Result[string, UrlError]`: the way back |
| `parse_query(text)`, `query(values)` | `a=1&b=2` as a `MultiMap[string, string]`, and the way back, also from a `map` |

### `Url`

An object whose fields can change:

| Field | Type | In the example |
|---|---|---|
| `scheme` | `string` | `https` |
| `user`, `password` | `string` | empty |
| `host` | `string` | `example.com` |
| `port` | `int32` | 443: that of the scheme when the text has none, and 0 when it is not `http`, `https`, `ws`, `wss`, or `ftp` |
| `path` | `string` | `/search`, encoded as in the text |
| `query` | `MultiMap[string, string]` ([SEP-080](080-more-collections.md)) | decoded |
| `fragment` | `string` | `top`, decoded |

| Method | Result |
|---|---|
| `to_string()` | the text; `print` and templates use it |
| `parts()` | `list[string]`: the parts of the path, decoded, without the empty ones |
| `join(reference)` | `Result[Url, UrlError]`: what a link on this page means |

### Rules

- **`parse` wants a whole URL**, with a scheme and, for `http` and `https`, a host. It follows RFC
  3986, and corrects nothing: a space, a `%` without two digits, or a wrong port is an error.
- The scheme and the host become lower case, and a port that the scheme has anyway is left out of
  the text. The path stays as it was, because `a%2Fb` and `a/b` are two paths.
- `to_string` writes a space in a query as `%20`. `parse` reads `+` as a space too, as forms send
  it.
- **`to_string` writes `***` in place of the password**, because URLs end up in logs. HTTP still
  sends the real one.
- A host with other letters than ASCII is an error for now. Its `xn--` form works. An IPv6 address
  has its brackets in the text, and none in `host`.
- The query is a `MultiMap`, so `a=1&b=2&a=3` is written as `a=1&a=3&b=2`, and `?q` as `?q=`.
- Escaped bytes that are no UTF-8 are an error, but not in the path, which stays encoded. `parts`
  shows them as `U+FFFD`.
- `to_string` escapes what a field has and its place does not take, also a new line, so that no
  field can change another part of the URL. A `%41` that is in a `path` stays.
- An error is a `UrlError` with a `message` and a `position`, which counts characters from 0.

## Implementation notes

- In Sigil. Tests: the examples of RFC 3986 for `join`, Python's `urllib` as the other side,
  random texts, and parsing what `to_string` wrote.

## Alternatives considered

- **To read URLs as browsers do.** They repair what is wrong, each a little differently, and a
  check in one place then sees another host than the request in the next.
- **Functions that take the text**, `url.host(text)`. They would parse it each time.

## Not included

- Host names in other alphabets, and templates such as `/users/{id}`, which belong to a framework.

## Revision history

### Update — 2026-12-28

- Recorded text and collection requirements for URLs and linked the HTTP interface.
