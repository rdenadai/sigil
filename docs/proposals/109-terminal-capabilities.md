---
sep: 109
status: proposed
proposed: 2026-12-27
approved:
implemented:
superseded-by:
---

# Terminal Capabilities

> **Status:** proposed. Answers [#737](https://git.rdenadai.dev/rdenadai/sigil/issues/737).

## Motivation

[SEP-044](044-process.md) and the current I/O APIs already let a program query
whether a file handle is a terminal. Interactive tools need the dimensions of
a particular terminal and a predictable policy for when to display color.

## Proposed interfaces

Add `std.system.terminal`.

- `terminal.size(output: File) -> Result[Option[Size], IoError]` observes a
  particular open file handle. `Size` has positive `columns` and `rows` in
  character cells.
- `terminal.supports_color(output: File, mode: ColorMode = ColorMode.Auto) -> bool`
  applies an output policy. The three modes are `Auto`, `Always`, and
  `Never`. In this proposal `supports_color` is the final policy decision,
  including explicit overrides. Review the name before stabilizing it.

```sigil
import std.files.io as io
import std.system.terminal as terminal

fn main():
    print(terminal.size(io.stdout()))
```

## Semantics

For an open file or redirected pipe, dimensions are normally absent. A terminal
reporting unknown dimensions also yields `None`. A closed file or a failed
system query yields the appropriate typed `IoError`. Query on demand because
the window might be resized and stdout and stderr can differ. Reuse existing
file handle ownership and the module's synchronous I/O rules.

The explicit `Always` and `Never` modes win. In `Auto`, a nonempty `NO_COLOR`
disables color, as do a non-terminal handle and a missing or `dumb` terminal
identifier. Otherwise `Auto` permits baseline color. This is a conservative
heuristic, with no promise about palette size, truecolor or user theme. The
library returns capability information without emitting any escape sequences.

Raw input and terminal mode changes remain separate. If needed later, use a
scoped guard with defined restoration behavior on return, failure and task
cancellation before adding a public setter.

## Validation

Use pseudo-terminals and redirected files and pipes. Check distinct streams,
window resizing, missing dimensions, closed handles and the explicit
override order with controlled environments. Test that queries themselves
write nothing to either output stream.
