# `std.system.log`: Logging

**Status: implemented.**

`std.system.log` writes what a program does, one line for each event, with the time, how important it is,
and values that a tool can search.

```sigil
import std.system.log as log

fn main() -> None:
    log.info('listening', {'port': 8080})
    log.warn('disk almost full', {'free_mb': 120})
```

```text
2026-12-25T10:00:00.123Z INFO  listening port=8080
2026-12-25T10:00:00.123Z WARN  disk almost full free_mb=120
```

Run [`37-logging.sl`](../../../examples/02-intermediate/37-logging.sl) for a complete program.

## Write a line

```text
fn debug(message: string, fields: map[string, Json] = {}) -> None
fn info(message: string, fields: map[string, Json] = {}) -> None
fn warn(message: string, fields: map[string, Json] = {}) -> None
fn error(message: string, fields: map[string, Json] = {}) -> None
fn enabled(level: Level) -> bool
```

Keep the message the same, and put what changes into the fields: `log.info('done', {'ms': 12})`, and
not ``log.info(`done in {ms} ms`)``. A tool can then find all lines of one kind.

A [`Json`](../formats/json.md) is a text, a number, a `bool`, `None`, or a list or map of them. For an object,
write `value.to_json()`. A [`Secret`](settings.md) is `***` in every form.

The fields are computed even when the level is off. Where that takes long, ask first:

```sigil
if log.enabled(Level.Debug):
    log.debug('state', {'rows': count_rows()})
```

## In a server

Report what a long-running program does with `log`. Each line is written at once. `print` writes to the standard
output, and into a pipe or a file that text waits in a buffer. An async program writes the buffer out before it
waits for the network or a timer with nothing else to run, but a busy server and a synchronous one can hold the
text for a long time. [`sigil lint`](../../tools/linting.md) warns about `print` in a module that starts a server.

Where a supervisor reads only the standard output, send the log there with
`log.setup(file='/dev/stdout')`. The lines keep their place between those of `print`, also when the output is a
redirected file or a socket.

## The same fields in several lines

```text
fn with_fields(fields: map[string, Json]) -> Logger
```

A `Logger` has `debug`, `info`, `warn`, and `error` too, and adds its fields to each line:

```sigil
let request = log.with_fields({'request': 'a81f'})
request.info('done', {'status': 200})      # ... INFO  done request=a81f status=200
```

A field of the line wins over the one of the `Logger` with the same name.

## Choose what is written

```text
fn setup(level: Level = Level.Info, format: Format = Format.Text, file: string = '') -> None
```

| `Level` | For |
|---|---|
| `Debug` | details that help to find a mistake |
| `Info` | what happens when all is well |
| `Warn` | something is wrong, and the program goes on |
| `Error` | something did not work |

Lines below the `level` are not written. Without `setup`, `Info` and above go to the standard error
output, where they do not mix with the result of the program.

- `Format.Json` writes each line as a JSON object, for tools that collect them:
  `{"time":"2026-12-25T10:00:00.123Z","level":"info","message":"done","status":200}`. A field named
  `time`, `level`, or `message` gets a `_` at the end.
- `file` is a file that grows. When a tool such as `logrotate` moves it away, the next line starts a
  new one. While the file cannot be opened, the lines go to the standard error output, after one line
  that says why.
- **Call it in `main`, and only there.** It holds for the whole program, also for its
  [workers](../concurrent/worker.md).
- The environment variables `LOG_LEVEL` and `LOG_FORMAT` win over it: `LOG_LEVEL=debug ./service`.

## Rules

- Each line is written at once. Lines of two workers do not mix, and none is lost when the program
  fails right after. So there is nothing to flush or to close.
- A line end in a text is written as `\n`, and other control characters as in JSON. Nobody can make a
  text that looks like another line.
- A log never stops the program. A line that cannot be written, for example on a full disk, is lost.
- [Async code](../../04-expert/02-async.md) can log. The line waits for the disk or the terminal, as
  `print` does.

[Standard library](../README.md)

Designed in: [SEP-083: Logging](../../../proposals/083-logging.md).
