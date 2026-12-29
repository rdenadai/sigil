---
sep: 065
status: implemented
proposed: 2026-12-24
approved: 2026-12-24
implemented: 2026-12-24
superseded-by:
categories: [serialization]
depends-on: [063]
related: [039, 067]
---

# TOML

> **Status:** implemented. Answers #210 with the API of [SEP-063](063-json.md), which comes first.

**Guide:** [`std.formats.toml`](../lang/std/formats/toml.md). **Example:** [`28d-toml-documents.sl`](../examples/02-intermediate/28d-toml-documents.sl).

## Motivation

TOML is the format of configuration files, `sigil.toml` among them. A Sigil program cannot read
its own configuration in it.

A TOML table is a `map`, as a JSON object is. So the two modules have the same functions, and the
same values: who knows `std.formats.json` knows `std.formats.toml`.

## Stage 1: maps

```sigil
import std.files.fs as fs
import std.formats.toml as toml
from std.formats.json import Json

fn main() -> Result[None, Error]:
    let config = try toml.parse(try fs.read_text('app.toml'))   # map[string, Json]
    print(config.get('title'))
    match config.get('server'):
        server: map[string, Json] => print(server.get('port', 8080))
        _ => print('no server')
    config.set('title', 'My app')
    try fs.write_text('app.toml', try toml.dump(config))
    return Ok(None)
```

| Function | Result |
|---|---|
| `parse(text: string)` | `Result[map[string, Json], TomlError]` |
| `dump(value: map[string, Json])` | `Result[string, TomlError]` |

There is no `parse_value`, because a TOML document is always a table, and no `indent`, because
TOML has one usual form.

| TOML | Sigil |
|---|---|
| table, inline table | `map[string, Json]` |
| array, array of tables | `list[Json]` |
| string, all four forms | `string` |
| integer, also `0x`, `0o`, `0b` | `int64` |
| float, also `inf` and `nan` | `float64` |
| boolean | `bool` |
| date, time | `string`, as it is in the file |

`Json` is the name of the type in `std.formats.json`. A TOML document as JSON is
`json.dump(try toml.parse(text))`, with no conversion between them.

### Reading

The reader accepts TOML 1.0, the version of `sigil.toml`, and nothing more.

- An integer that does not fit in an `int64` is an error, as the standard asks.
- A key or a table that is defined twice is an error, also through dotted keys.
- Dates and times are checked, and come as text: `'2026-12-24T10:00:00Z'`. `date.parse`
  reads those with a day (a time alone stays a text), and a record can have a field of the type
  `Date` (SEP-067, #208).
- At most 128 levels, as in JSON. The keys keep the order of the file.

`TomlError` has `message`, `line`, `column`, and `path`, with the rules of `JsonError`.

### Writing

- In each table the plain values come first, and then its tables as `[server]` and its lists of
  tables as `[[user]]`. TOML needs this order. A list with other values too is written on one line.
- A field that is `None` is left out, because TOML has no `null`. `config.get('name')` gives
  `None` for it after reading, as before. A `None` in a list is an error, because the
  positions of the others would change.
- Strings and numbers are written as in JSON, with `inf` and `nan` too.
- More than 128 levels are an error.

`parse(dump(x))` is equal to `x`, for each `x` without `None` and NaN that `dump` accepts.

**What is lost.** A file that is read and written again has no comments, its layout is the one
above, and a date is a text in quotes. So `dump` is for files that programs write, and not for
changing one value in a file that a person maintains.

## Stage 2: records

```sigil
@derive(FromJson, ToJson)
record Config:
    title: string
    port: int32 = 8080

let config = try toml.parse_as[Config](text)
```

`FromJson` and `ToJson` are those of stage 2 of [SEP-063](063-json.md). They work on the same
values, so a record that reads JSON reads TOML, and `@derive` learns nothing new.
`parse_as[T: FromJson](text)` gives `Result[T, TomlError]`, and `dump` takes a `ToJson` that gives
a table; any other is an error when the program runs, because `to_json` gives a `Json` of any form.

The error of a value has its `path`, and 0 as line and column. Its words are those of `std.formats.json`, so
a table is called an object there: `server: expected an object but got 3`.

## Implementation notes

- `src/std/formats/toml.sl` in Sigil. `parse` is declared `pure`. For the other two the compiler decides it at
  each call, as in `std.formats.json`, because the methods of a class can do anything.
- What both modules need has one place, `src/std/formats/document.sl`: positions, numbers, and quoted text.
  The guide has no page for it, because no program needs it.
- An array of tables counts as two levels of the 128: the list, and the table in it.
- The compiler keeps its own reader for `sigil.toml`, which is Python.
- Tests: the cases of `toml-test`, valid and invalid; round trips from a property test, also
  against the reader of Python; memory checks on errors in the middle of a deep value.

## Alternatives considered

- **A type `Toml` of its own**, with dates in it. The compiler would need a second type that
  contains itself, and each function that works on a document would exist twice.
- **`config.get('server.port')`** for a path. A key may contain a dot, and a map has one `get`.
- **`None` as an error in `dump`.** Every optional field of a record would then need a check.
- **Reading row by row**, as `std.formats.csv` does. A table may go on at any place in the file, so
  nothing is complete before its end, and configuration files are small.
- **Keeping comments and layout.** It needs a document type with its own functions, not a map.

## Decisions

| Question | Decision |
|---|---|
| Dates and times in the map: text, or a `Date`? | text, as in JSON: the values stay the same type `Json`, and `dump` then writes them in quotes |
| A field that is `None` in `dump`: left out, or an error? | left out |
| The error of a value in `parse_as`: line and column, or the path? | the path, as in JSON: the values no longer know their place |
| The end of a line in a text of several lines | always `\n`, also when the file has `\r\n` |

## Not included

- Changes to a file that keep its comments.

## See also

- [SEP-063: JSON](063-json.md)
- [SEP-039: Package Manager](039-package-manager.md)

## Revision history

### Update — 2026-12-28

- Recorded the shared JSON decoding contract and linked package metadata and date
  handling.
