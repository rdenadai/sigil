---
sep: 075
status: proposed
proposed: 2026-12-25
approved:
implemented:
superseded-by:
---

# Settings

> **Status:** proposed. Answers #215. Uses the way in which [SEP-063](063-json.md) fills a record.

## Motivation

A service gets its port, its database, and its passwords from the environment, and on the computer
of a developer from a file `.env`. With `std.env` each value is a text that may be missing, and
each program writes the same checks. A mistake is found when the value is used, not at the start.

## Proposal

The settings are a record. There is no new keyword:

```sigil
import std.settings as settings
from std.settings import Secret, Settings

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
SettingsError: 3 settings are wrong
  DATABASE_URL is missing
  PORT: expected an int32
  LEVEL: requires value in ['info', 'debug']
```

- The message never shows a value, because people put passwords in the wrong place.
- It says so when a name in `.env` looks like a field: `DATABSE_URL in .env: did you mean
  DATABASE_URL?`

### Fields

| Type | Text |
|---|---|
| `string` | as it is |
| numbers | as `int32(text)` reads them |
| `bool` | `true`, `false`, `1`, `0` |
| `Option[T]` | `None` when it is not set |
| `list[T]` | values between commas: `HOSTS=a.com,b.com` |
| a type with a condition | checked, such as `port: Port` with `type Port = int32 where value in 1..65536` |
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
- A line that is none of these is an error with its number.
- The file is searched for in the current directory only, so no file of a parent is used by
  surprise.
- `load` does not change the environment, and child processes do not get the values.

## Implementation notes

- `@derive(Settings)` writes a function for the record, with the machinery of `FromJson`:
  defaults, `Option`, and conditions behave alike.
- `Secret` is a class whose objects never change. Records of settings may hold it, by the
  exception that `Date` has ([SEP-067](067-dates.md)).
- `load` reads a file, so it blocks. Call it at the start, before the first `await`.
- Tests: each place against the others, all types, all mistakes together, the file format against
  `python-dotenv`, and no message, print, or JSON with a secret in it.

## Alternatives considered

- **`settings AppConfig:`**, a new keyword. A record already has fields, types, and defaults.
- **Any record, without `@derive`.** Less to write, but JSON asks for it, and the reason is the
  same: the author says that this record comes from outside.
- **The arguments of the program as a fourth place.** They have a form of their own (`--port 80`),
  help texts, and commands. That is another module.

## Open questions

| Question | Recommendation |
|---|---|
| Read `.env` without being asked? | yes, only from the current directory, and the environment wins |
| Suggest the right name for a typing mistake in `.env`? | yes, in the error for a missing field |

## Not included

- Records inside records, other formats (`std.toml` reads them), and settings that change while
  the program runs.
