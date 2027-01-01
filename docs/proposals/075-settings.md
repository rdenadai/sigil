---
sep: 075
status: implemented
proposed: 2026-12-25
approved: 2026-12-25
implemented: 2026-12-25
superseded-by:
categories: [system]
depends-on: [057, 063]
related: [067, 083]
---

# Settings

> **Status:** implemented. Answers #215. Uses the way in which [SEP-063](063-json.md) fills a record.

**Guide:** [`std.system.settings`](../lang/std/system/settings.md). **Example:** [`33-settings.sl`](../examples/02-intermediate/33-settings.sl).

## Motivation

A service gets its port, its database, and its passwords from the environment, and on the computer
of a developer from a file `.env`. With `std.system.env` each value is a text that may be missing, and
each program writes the same checks. A mistake is found when the value is used, not at the start.

## Proposal

The settings are a record. There is no new keyword:

```sigil
import std.system.settings as settings
from std.system.settings import Secret, Settings

@derive(Settings)
record AppConfig:
    host: string = '127.0.0.1'
    port: int32 = 8080
    debug: bool = false
    database_url: string
    api_token: Secret

fn main() -> Result[None, Error]:
    let config = try settings.load[AppConfig]()
    print(`listening at {config.host}:{config.port}`)
    print(config.api_token)                             # ***
    connect(config.database_url, config.api_token.reveal())
    return Ok(None)
```

```text
# .env
DATABASE_URL=postgres://localhost/shop
API_TOKEN='a b#c'
```

The field `database_url` comes from `DATABASE_URL`. A value is taken from the first place that has
it:

1. the environment of the program
2. the file `.env`
3. the default in the record

`load[T](env_file='.env', prefix='')` has two options:

- `env_file` names another file. A `.env` that is missing is fine; another file that is missing is
  an error. `env_file=''` reads none.
- With `prefix='SHOP_'`, the field `port` comes from `SHOP_PORT`.

### All mistakes at once

```text
3 settings are wrong
  PORT: expected an int32
  LEVEL: expected one of 'Info', 'Debug'
  DATABASE_URL is missing
  DATABSE_URL in .env: did you mean DATABASE_URL?
```

- `SettingsError` has this text as its `message`. The lines follow the order of the fields.

- The message never shows a value, because people put passwords in the wrong place.
- Below a setting that is missing stand the names like it that no field uses, from the file and from the
  environment. A typing mistake for a field with a default is not found: the default is taken.

### Fields

| Type | Text |
|---|---|
| `string` | as it is |
| numbers | as `int32(text)` reads them |
| `bool` | `true`, `false`, `1`, `0` |
| `Option[T]` | `None` when it is not set |
| `list[T]` | values between commas: `HOSTS=a.com,b.com` |
| a type with a condition | checked, such as `port: Port` with `type Port = int32 where value in 1..65536` |
| an enum whose variants have no fields | the name of a variant |
| `Secret` | a text that does not show itself |

`print`, templates, and JSON write a `Secret` as `***`, also when the whole record is printed.
Only `reveal()` gives the text.

### The file

```text
# a comment
export HOST=0.0.0.0        # `export` is ignored, and so is this
NAME=Ana Maria
KEY='as it is: $x \n #'
TEXT="two\nlines"
```

- UTF-8. Without quotes, the value ends before ` #` and has no space at its ends. In `'...'`
  nothing has a meaning, and in `"..."` `\n`, `\t`, `\"`, and `\\` have.
- `$NAME` is not replaced: what stands there is the value.
- A line that is none of these is an error with its number, also when a quote does not end in its line.
- The last line of a name wins. A set but empty value is an empty text, not a missing one.
- The file is searched for in the current directory only, so no file of a parent is used by
  surprise.
- `load` does not change the environment, and child processes do not get the values.

## Implementation notes

- `@derive(Settings)` writes a function for the record, with the machinery of `FromJson`
  (`src/analyzer/json_methods/settings.py`): defaults, `Option`, conditions, and the invariant of the
  record behave alike. The function reads every field before it returns the first error. As with
  `FromRow`, each field needs a type, and the record takes no type parameters.
- `Secret` is a class whose objects never change. Records of settings may hold it, by the
  exception that `Date` has ([SEP-067](067-dates.md)).
- `load` reads a file, so it blocks, and an `async` function cannot call it. An `async` program calls it
  outside of the functions, `let loaded = settings.load[AppConfig]()`, which runs before `main`, and
  `main` starts with `let config = try loaded`.
- Tests: each place against the others, all types, all mistakes together, the file format against
  the values that `python-dotenv` reads, and no message, print, or JSON with a secret in it.

## Alternatives considered

- **`settings AppConfig:`**, a new keyword. A record already has fields, types, and defaults.
- **Any record, without `@derive`.** Less to write, but JSON asks for it, and the reason is the
  same: the author says that this record comes from outside.
- **The arguments of the program as a fourth place.** They have a form of their own (`--port 80`),
  help texts, and commands. That is another module.

## Decisions

| Question | Decision |
|---|---|
| Read `.env` without being asked? | yes, only from the current directory, and the environment wins |
| Suggest the right name for a typing mistake in `.env`? | yes, in the error for a missing field |

## Not included

- Records inside records, other formats (`std.formats.toml` reads them), and settings that change while
  the program runs.

## Revision history

### Update — 2026-12-28

- Connected settings to environment access and JSON record decoding.
