# `std.formats.toml`: TOML

**Status: implemented.**

TOML is a format for configuration files. A TOML table is an ordinary `map`, with the values of
[`std.formats.json`](json.md). `parse` reads a text, and `dump` writes one:

```sigil
import std.formats.toml as toml

fn main() -> Result[None, Error]:
    let config = try toml.parse('title = "Shop"\nserver.port = 8080')
    config.set('title', 'My shop')
    print(try toml.dump(config))
    return Ok(None)
```

This prints:

```toml
title = "My shop"

[server]
port = 8080
```

For a file, use `toml.parse(try fs.read_text(path))` with [`std.files.fs`](../files/fs.md). Complete program:
[`28d-toml-documents.sl`](../../../examples/02-intermediate/28d-toml-documents.sl).

## Functions

```text
fn parse(text: string) -> Result[map[string, Json], TomlError]
fn parse_as[T: FromJson](text: string) -> Result[T, TomlError]
fn dump[T: ToJson](value: T) -> Result[string, TomlError]
```

- `parse` gives the document as a map. [Reading and changing a field](json.md#reading-and-changing-a-field)
  works as with JSON.
- `parse_as` gives a [record](#records), or any other type with `FromJson`.
- `dump` takes a map, a record, or any other type whose `to_json` gives a map. Reading the text
  back gives an equal value, without the fields that are `None`.
- `parse` is [pure](../../04-expert/12-pure-functions.md), and so are the other two unless a class or a
  default prints or changes something. So a function with a fixed document can run in the compiler, with
  [`comptime`](../../04-expert/18-comptime.md).

## Values

| TOML | Sigil |
|---|---|
| table, inline table | `map[string, Json]` |
| array, array of tables | `list[Json]` |
| string, all four forms | `string` |
| integer, also `0x`, `0o`, `0b` | `int64` |
| float, also `inf` and `nan` | `float64` |
| boolean | `bool` |
| date, time, or both | `string`, as it is in the file |

A date is checked, and stays a text: `2026-12-24` in the file is `'2026-12-24'` in the map.

`dump` writes the plain values of a table first, and then its tables as `[server]` and its lists
of tables as `[[user]]`. A field that is `None` is left out, because TOML has no `null`. A `None`
inside a list is an error.

`dump` writes only values. A file that is read and written again loses its comments and its
layout, and its dates get quotes. So use it for files that programs write, and not to change a file that a
person maintains.

## Records

The protocols of [`std.formats.json`](json.md#records) serve TOML too. A record that reads JSON reads TOML:

```sigil
import std.formats.toml as toml
from std.formats.json import FromJson, ToJson

@derive(FromJson, ToJson)
record Server:
    host: string
    port: int32 = 8080

@derive(FromJson, ToJson)
record Config:
    title: string
    server: Server

fn main() -> Result[None, Error]:
    let config = try toml.parse_as[Config]('title = "Shop"\n[server]\nhost = "::1"')
    print(config.server.port)
    return Ok(None)
```

This prints `8080`. The rules for missing fields, defaults, and numbers are those of JSON, and so are
the words of a message: `server: expected an object but got 3` means a table.

## What is an error

`TomlError` is a record:

| Field | Value |
|---|---|
| `message: string` | the place and the problem, as in `line 3, column 8: expected a value but got the end of the line` |
| `line: int64`, `column: int64` | the place in the text, from 1. The column counts characters. Both are 0 when the text is TOML and the problem is a value, and in an error of `dump` |
| `path: string` | the value with the problem, as in `server.port` or `tags[1]`, or an empty text |

`parse` accepts TOML 1.0 and nothing more. These are errors too:

- the same key or the same table twice, also through a key with dots;
- an integer that an `int64` cannot hold, and a number over the largest `float64`;
- a date that no calendar has, such as `2026-02-30`.

Both `parse` and `dump` accept at most 128 values inside each other.

[Standard library](../README.md)

Designed in: [SEP-065: TOML](../../../proposals/065-toml.md).
