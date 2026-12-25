# `std.system.settings`: Settings of a Program

**Status: implemented.**

`std.system.settings` fills a record from environment variables and, on the computer of a developer, from a
file `.env`. A setting that is missing or wrong stops the program at its start, and not later, when
it is used.

```sigil
import std.system.settings as settings
from std.system.settings import Secret, Settings

@derive(Settings)
record AppConfig:
    host: string = '127.0.0.1'
    port: int32 = 8080
    database_url: string
    api_token: Secret

fn main() -> Result[None, Error]:
    let config = try settings.load[AppConfig]()
    print(`listening at {config.host}:{config.port}`)
    print(config.api_token)                      # ***
    return Ok(None)
```

The field `database_url` comes from the variable `DATABASE_URL`. The first of these places that has
it wins:

1. the environment
2. the file `.env` in the current directory
3. the default in the record

Run [`33-settings.sl`](../../../examples/02-intermediate/33-settings.sl) for a complete program.

## `load`

```text
fn load[T: Settings](env_file: string = '.env', prefix: string = '') -> Result[T, SettingsError]
```

- `env_file` names another file. A `.env` that does not exist is fine, and another file that does
  not exist is an error. `env_file=''` reads no file.
- With `prefix='SHOP_'`, the field `port` comes from `SHOP_PORT`.
- `load` does not change the environment, so child processes do not get the values of the file.

`load` reads a file, so an `async` function cannot call it. In an `async` program, call it outside of the
functions. That runs before `main`, which then handles the error:

```sigil
let loaded = settings.load[AppConfig]()

async fn main() -> Result[None, Error]:
    let config = try loaded
    print(config.port)
    return Ok(None)
```

## Fields

A record gets the protocol `Settings` from `@derive(Settings)`. Each field needs a type.

| Type | Text |
|---|---|
| `string` | as it is |
| `int8`, `int32`, `int64`, `byte`, `float32`, `float64` | as `int32(text)` reads them |
| `bool` | `true`, `false`, `1`, or `0` |
| `Option[T]` | `None` when it is not set |
| `list[T]` | values between commas: `HOSTS=a.com, b.com`. An empty text is an empty list |
| a [refinement type](../../04-expert/15-refinement-types.md) | checked: `port: Port` with `type Port = int32 where value in 1..65536` |
| an [enum](../../03-advanced/08-enums.md) whose variants have no fields | the name of a variant, such as `Debug` |
| `Secret` | a text that does not show itself |

A variable that is set but empty has the empty text: it wins over the file and the default.

For a setting with a few fixed values, declare an enum:

```sigil
enum Level:
    Info
    Debug
```

With the field `level: Level = Level.Info`, `LEVEL=Debug` gives `Level.Debug`.

## Secrets

`print`, templates, and JSON write a `Secret` as `***`, also when they write the whole record. Only
`reveal()` gives the text:

```sigil
connect(config.database_url, config.api_token.reveal())
```

```text
class Secret
fn reveal() -> string
fn equals(other: Secret) -> bool
fn to_string() -> string
fn to_json() -> Json
```

`a == b` calls `equals`. The last two give `***`.

Take `Secret` for each password and token, and for a URL with a password in it. `Secret('text')`
makes one, for a test or a default.

## Errors

`SettingsError` is a record with a `message: string`, which has every mistake at once:

```text
3 settings are wrong
  PORT: expected an int32
  LEVEL: expected one of 'Info', 'Debug'
  DATABASE_URL is missing
  DATABSE_URL in .env: did you mean DATABASE_URL?
```

It never shows a value, because it could be a password in the wrong place.

## The file

```text
# a comment
export HOST=0.0.0.0        # `export` is ignored, and so is this
NAME=Ana Maria
KEY='as it is: $x \n #'
TEXT="two\nlines"
```

- Without quotes, the value ends before a space with `#`, and has no space at its ends.
- In `'...'` nothing has a meaning. In `"..."`, `\n`, `\t`, `\"`, and `\\` have.
- `$NAME` is not replaced.
- When a name comes twice, the last line wins.
- Any other line is an error with its number: `.env, line 2: expected NAME=value`.

Do not commit a `.env` with passwords.

[Standard library](../README.md)

Designed in: [SEP-075: Settings](../../../proposals/075-settings.md).
