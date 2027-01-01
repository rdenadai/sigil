---
sep: 109
status: accepted
proposed: 2026-12-27
approved: 2026-12-29
implemented:
superseded-by:
categories: [system, text]
depends-on: [056, 061]
related: [057, 071]
---

# Terminal Input, Output and Events

> **Status:** accepted on 2026-12-29. Implementation tracked in [#737](https://git.rdenadai.dev/rdenadai/sigil/issues/737).

## Motivation

[SEP-044](044-process.md) and the current I/O APIs already let a program query
whether a file handle is a terminal. Interactive tools need the dimensions of
a particular terminal and a predictable policy for when to display color.

## Interfaces

Add `std.system.terminal`. Reuse `File`, `File.is_terminal()` and `IoError`
from `std.files.io`. Take explicit handles so stdout can carry machine
output while stderr shows progress. Borrow every handle for the duration
of the call. All device operations use the synchronous blocking contract.

### Capabilities and styling

- `size(output: File) -> Result[Option[Size], IoError]` reads positive
  `columns` and `rows` in character cells as int32. A redirected stream
  or unknown dimensions yield `Ok(None)`. Query afresh on each call.
- `supports_color(output: File, mode: ColorMode = ColorMode.Auto) -> bool`
  decides whether to emit style sequences. Always and Never override
  detection. Auto requires a terminal, a present nonempty TERM other than
  `dumb`, and an absent or empty NO_COLOR. Detection failure disables Auto.
- `write(output: File, text: string, style: Style, mode: ColorMode = ColorMode.Auto) -> Result[None, IoError]`
  writes one styled run or plain text. `style(fg: Color = Color.Default,
  bg: Color = Color.Default, bold: bool = false, underline: bool = false)
  -> Style` builds the style. Color includes Default, Black, Red, Green,
  Yellow, Blue, Magenta, Cyan and White. Use ANSI SGR for styled output,
  including a reset after the run. Plain output emits no extra bytes.

### Screen and cursor

Each of `clear(output: File)`, `move_cursor(output: File, x: int32, y: int32)`,
`hide_cursor(output: File)` and `show_cursor(output: File)` returns
`Result[None, IoError]`. Clear erases the visible screen and homes the
cursor. Position (0, 0) is the top left. Validate negative coordinates,
coordinate conversion overflow and known bounds before writing. If the
terminal cannot report its size, let it clamp valid coordinates. Visibility
requests are idempotent. Reject a redirected or unsupported output for
screen controls even in Always mode.

### Raw input and resize events

- `raw[T](input: File, work: Callable[Input, Result[T, IoError]] & {Blocking}) -> Result[T, IoError]`
  saves the terminal mode, disables canonical buffering, echo and local
  signal-key interpretation, runs work once, then restores the saved mode.
- `session.read() -> Result[Option[Event], IoError]` waits for input or
  resize. `session.read_key() -> Result[Option[Key], IoError]` waits for
  a key and skips resize events. End of input yields `Ok(None)`.
- Event carries either a Key or a new Size for the input terminal.
  Key has a code, optional scalar text, and flags for control, alt and
  shift where observable. Codes cover Text, Enter, Tab, Escape, Backspace,
  Delete, Home, End, arrows and Unknown. Report control bytes as keys in
  raw mode. Do not infer modifiers a terminal did not encode.

## Complete example

```sigil
import std.files.io as io
import std.system.terminal as term

fn read_one(session: term.Input) -> Result[None, io.IoError]:
    let event = try session.read()
    print(event)
    return Ok(None)

fn main() -> Result[None, io.IoError]:
    let output = io.stderr()
    let input = io.stdin()
    let prompt = term.style(fg=term.Color.Green, bold=true)
    try term.write(output, 'Press a key or resize\n', prompt)
    try output.flush()
    if input.is_terminal():
        return term.raw(input, read_one)
    return Ok(None)
```

With redirected stdin the program writes a prompt and exits. With a
terminal it prints one event and restores the input mode. A redirected
stderr receives plain text under Auto regardless of the stdin device.

## Semantics and errors

Use `Closed` for closed handles or an escaped session after restoration,
`InvalidArgument` for invalid coordinates and incompatible devices,
`InvalidData` for malformed UTF-8 and `Other { errno }` for unsupported
platform operations. Writes propagate the underlying file error. Text is
written verbatim, so applications must escape untrusted control codes.

Only one session may own a physical terminal at once, including through
aliased handles. Reject competing or nested access before changing mode.
Block concurrent reads through the file API during the session. Invalidate
the session before releasing the device. Always attempt restoration on
normal return, propagated errors and cooperative cancellation. If restoration
fails, return the restoration error with context about any earlier failure.
A forced process exit cannot guarantee cleanup. Raw mode concerns input.
Code hiding the cursor must arrange a matching show on every ordinary exit.

## Implementation notes and performance

Implement policy, escape encoding and event decoding in Sigil. Isolate mode,
dimension and readiness operations in platform adapters. Coordinate resize
notifications with existing runtime signal handling. Coalesce consecutive
sizes, retain the newest, and unregister on every exit. Wait for device
readiness without spinning. Use a bounded 64-byte key buffer and a 30 ms
continuation deadline after Escape. A lone Escape yields Escape. An incomplete
prefix on timeout replays remaining bytes in order. Consume unknown complete
sequences as Unknown. Split an overlong sequence at the bound with an Unknown
event so each read can make progress.

Target constant event scratch and linear output cost. In `tests/benchmarks/`
measure styled and plain throughput, idle CPU, peak memory and key latency
under resize bursts with pseudo-terminals. Verify early cancellation wakes
a blocked reader before handing the terminal back.

## Decisions and alternatives considered

A scoped callback gives restoration one owner. Separate mode setters would
leave recovery to every early return. Keep direct file queries for simple
programs. Widgets, layout, progress bars, menus and terminal emulation
belong in packages.

## Validation

Test independent streams, missing dimensions, closed handles, explicit
color overrides, unsupported devices, control byte output and query silence.
Inject split UTF-8, Escape timeouts, short writes, EOF, competing sessions,
callback failures, cancellation and restore failures. Compare terminal
flags before and after each run and check for leaked listeners.

## Revision history

### Update — 2026-12-28

- Expanded terminal queries to include styled output, cursor control, scoped raw input
  and resize events. Specified restoration on ordinary exits.
- Indexed the proposal under `system`, `text` and recorded prerequisites for
  implementation planning.

### Update — 2026-12-29

- Accepted the terminal APIs. Existing console I/O is unchanged.
