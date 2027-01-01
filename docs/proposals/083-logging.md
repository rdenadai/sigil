---
sep: 083
status: implemented
proposed: 2026-12-25
approved: 2026-12-25
implemented: 2026-12-25
superseded-by:
categories: [system]
depends-on: [042]
related: [057, 075]
---

# Logging

> **Status:** implemented. Answers #336.

**Guide:** [`std.system.log`](../lang/std/system/log.md). **Example:** [`37-logging.sl`](../examples/02-intermediate/37-logging.sl).

## Motivation

`print` says what a program did, but not when, not how important it is, and not in a form that a
tool can search. Every service writes its own function for that.

## Proposal

```sigil
import std.system.log as log
from std.system.log import Level

fn main() -> None:
    log.setup(level=Level.Debug)
    log.info('listening', {'port': 8080})
    log.warn('disk almost full', {'free_mb': 120})

    let request = log.with_fields({'request': 'a81f'})
    request.info('done', {'status': 200, 'ms': 12})
    request.error('payment failed', {'reason': 'timeout'})
```

```text
2026-12-25T10:00:00.123Z INFO  listening port=8080
2026-12-25T10:00:00.123Z WARN  disk almost full free_mb=120
2026-12-25T10:00:00.124Z INFO  done request=a81f status=200 ms=12
2026-12-25T10:00:00.124Z ERROR payment failed request=a81f reason=timeout
```

| Function | Meaning |
|---|---|
| `debug`, `info`, `warn`, `error` | write one line: a message, and a `map[string, Json]` if you like |
| `with_fields(fields)` | a `Logger` with the same four functions, which adds the fields to each line |
| `setup(level=Level.Info, format=Format.Text, file='')` | what to write, how, and where. Without it, `info` and above go to the standard error output |

The enum `Level` has `Debug`, `Info`, `Warn`, and `Error`. `Format.Json` writes one
JSON object for each line, for tools that collect them:
`{"time":"...","level":"info","message":"done","request":"a81f","status":200,"ms":12}`.

### Rules

- **`setup` holds for the whole program**, its workers included. Only `main` should call it: a
  module that logs does not decide where the lines go. The environment variables `LOG_LEVEL` and
  `LOG_FORMAT` win over it.
- A line is written at once and as a whole, so lines of two workers never mix, and none is lost
  when the program fails right after. There is no buffer, so there is no `flush` and no `close`.
- A line end in a message or a field is written as `\n`, so that nobody can fake a line. Other
  control characters are written as in JSON, because some change what a terminal shows.
- In the text form, a field with a space, a `=`, or a `"` in it is in quotes, and lists and maps are
  JSON: `reason="time out" sizes=[1,2]`.
- A field of a line wins over the one of its `Logger` with the same name. In JSON, a field named
  `time`, `level`, or `message` gets a `_` at the end.
- A `Secret` ([SEP-075](075-settings.md)) is `***`, as `secret.to_json()` or in a text. The compiler
  does not accept the `Secret` itself, or any other object, as a field.
- A log never stops the program. When a line cannot be written, it is dropped. A value of
  `LOG_LEVEL` or `LOG_FORMAT` that is no name of a level or a form is ignored.
- A level that is off costs one comparison, but its fields are computed. Where they are expensive,
  ask `log.enabled(Level.Debug)` first.
- The file is opened for appending. When another program moves it away, as `logrotate` does, the
  next line starts a new one. A relative path is one of the folder where the program runs.
- `/dev/stdout` and `/dev/stderr` name the descriptors that the program has, and are not opened again.
- While a file cannot be opened, its lines go to the standard error output, after one line that says
  why. A wrong path would otherwise lose every line without a word.

## Implementation notes

- In Sigil, with one native function that writes a line with a single `write`. The settings are in
  the runtime, not in a module, because each worker has its own modules.
- Tests: many workers at once, a full disk, a moved file, JSON that `std.formats.json` reads back, no
  secret in any form.

## Alternatives considered

- **`Logger.new(config)`, given to every function.** Correct, but each function would need one
  more parameter for something that has no influence on its result.
- **A buffer or a thread that writes later.** Faster, and the last lines before a crash, which
  matter most, are gone.

## Decisions

| Question | Decision |
|---|---|
| The standard error output, or the standard output? | the error output: the other one belongs to the result of a tool |
| Fewer levels? | these four; a fatal error is `error` and then the end |

## Not included

- Files that change by size or date, and sending lines over the network. Tools of the system do
  both.

## Revision history

### Update — 2026-12-28

- Linked logging configuration to environment access and typed settings.

### Update — 2026-12-30

- `file='/dev/stdout'` and `file='/dev/stderr'` write to the descriptor that the program already has, after the
  buffered text of `print`. Opening them again overwrote lines of a redirected file and failed on a socket.
