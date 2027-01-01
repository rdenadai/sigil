---
sep: 100
status: accepted
proposed: 2026-12-27
approved: 2026-12-29
implemented:
superseded-by:
categories: [system, toolchain]
depends-on: [016, 018, 057, 058]
related: [051, 063, 075]
---

# Typed Command-Line Options

> **Status:** accepted on 2026-12-29. Implementation tracked in [#729](https://git.rdenadai.dev/rdenadai/sigil/issues/729).

## Motivation

[SEP-057](057-program-arguments-and-environment.md) gives programs the original
argument list. Applications still have to interpret each option, parse its
value, report errors and keep help text in sync with the parser.

## Interfaces

A record is the entire option schema. Read its fields directly. A program
that needs subcommands uses an enum with one variant per command. The
compiler discovers the schema at the call site, as it does for typed
decoding in [SEP-063](063-json.md). No parser builder or runtime registry
is involved.

- `cli.parse[T](args: list[string] = env.args(), prefix: string = '') -> Result[Parsed[T], CliError]`
  reads arguments after the executable name. Omit the list to read `env.args()`
  or pass a list for a test. A nonempty prefix opts into environment lookup.
- `Parsed[T]` has `Values { args: T }` and `Help { text: string }`.
  The caller chooses the output stream and exit code. Neither branch prints.
- `cli.help[T]() -> string` generates the same top-level usage as `--help`.
  List fields in declaration order with their types, required markers,
  aliases and repeatability. Never evaluate defaults to print help.
- `CliError` has `reason: CliReason`, `message: string`,
  `index: Option[int64]` and `name: Option[string]`. Indices start at zero.
  Names identify options, positional fields, subcommands or environment keys.

## Complete examples

```sigil
import std.system.cli as cli

record Options:
    port: int32 = 8080
    debug: bool = false
    tag: list[string] = []

fn main() -> Result[None, Error]:
    try show_options()
    return Ok(None)

fn show_options() -> Result[None, cli.CliError]:
    match try cli.parse[Options](prefix='APP_'):
        Help { text } => print(text)
        Values { args } => print(`{args.port} {args.debug} {args.tag}`)
    return Ok(None)
```

With `APP_PORT=8000`, `server --debug --tag a --tag b` selects port 8000,
sets debug and keeps both tags in order. Adding `--port=9000` selects 9000.
Running `server --help` works even with an invalid `APP_PORT`.

The generated usage for this record is independent of the executable path.

```text
Usage: [OPTIONS]
  -p, --port <int32>
  -d, --debug / --no-debug
  -t, --tag <string>   repeatable
  -h, --help
```

### Commands and positional arguments

```sigil
import std.system.cli as cli

record BuildOptions:
    source: string
    optimize: bool = false

record TestOptions:
    filter_text: Option[string] = None

enum Command:
    Build { options: BuildOptions }
    Test { options: TestOptions }

fn main() -> Result[None, Error]:
    try dispatch()
    return Ok(None)

fn dispatch() -> Result[None, cli.CliError]:
    match try cli.parse[Command](['build', 'main.sl', '--optimize']):
        Help { text } => print(text)
        Values { args } => match args:
            Build { options } => print(options.source)
            Test { options } => print(options.filter_text)
    return Ok(None)
```

The example prints `main.sl`. Each command accepts only its own options.
`test --filter-text=lexer` selects `Test`. `build --help` describes
`BuildOptions` without requiring a source. `--help` alone lists commands.

## Semantics

A scalar without a default is a required positional. Positionals follow
field order. A default makes a scalar a named option. Use `Option[T]`
for a named value that can be absent, `bool = false` for a switch and
`list[T] = []` for repeated options. Allow `--debug` and `--no-debug`
for the same switch regardless of its default. A positional list without a default
captures zero or more remaining positionals and must be last among them.

Convert ASCII snake_case fields to kebab-case and command variants from
PascalCase to kebab-case, splitting before an uppercase letter following a
lowercase letter or digit. Always accept the long spelling. Reject duplicate
long names, including generated negative spellings, at analysis time.

### Short names without field annotations

Within each command, visit named fields once in declaration order. Start
with `h` reserved for help. The first named field starting with an available
lowercase ASCII letter claims it. Later fields with that initial keep
their long spelling only. A single-letter field obeys the same rule.
Neither positionals nor generated negative spellings claim a letter.
Reject a field whose long spelling would be `--help`. The parser and help
renderer use the same generated table.

```sigil
import std.system.cli as cli

record Server:
    port: int32 = 8080
    profile: string = 'local'

fn main() -> Result[None, Error]:
    try show_profile()
    return Ok(None)

fn show_profile() -> Result[None, cli.CliError]:
    match try cli.parse[Server](['-p', '9000', '--profile', 'dev']):
        Help { text } => print(text)
        Values { args } => print(`{args.port} {args.profile}`)
    return Ok(None)
```

The program prints `9000 dev`. Appending `profile` leaves `-p` bound to
`port`. Report a lint warning at the later field with the owning field
and the usable spelling, for example `-p belongs to port, use --profile`.
Never silently pick a different letter. The lookup is independent of
argument order, which fields have values and whether defaults are used.

Appending named fields preserves all previous aliases. Inserting before
an owner, reordering, renaming or deleting it can transfer a letter. A
stateless derivation cannot recover an earlier schema from the new one.
Treat the order of owners as public CLI surface. Pin generated help and
representative old command lines in compatibility tests. No build history,
sidecar file or field metadata is required.

### Reading values

Accept `--port 80`, `--port=80` and `-p 80`. A signed numeric value can
start with a minus. A following option or `--` cannot supply a missing
value. Use the equals form for a string starting with a dash. After `--`
every token is positional. A help request ends scanning at that position.
Earlier syntax or conversion errors prevail. Reject repeated scalar options
even across aliases or opposite switch spellings.

Read each named field from the first available source.

1. Command line, collecting all occurrences of a list.
2. If opted in, the prefix followed by the uppercased field name.
   For a command insert the uppercase command name and an underscore.
   `APP_TEST_FILTER_TEXT` belongs to `test`. A list takes one literal
   environment value, including an empty string. Never split on commas.
3. The declared default, or `None` for an absent optional field.

Only consult a lower-priority source for missing fields. Apply
[SEP-058](058-core-protocols.md) `Parsable` conversion once to the selected
scalar. Accept `true` or `false` for environment switches. Use the existing
record construction rules for defaults and invariants. Environment reads
follow [SEP-057](057-program-arguments-and-environment.md).
Reading a file remains the job of [settings](075-settings.md).

## Error handling

Reject unsupported schema types and ambiguous field names at their
declarations, with the instantiation site as context. Initially require
pure conversions and defaults. An enum variant has either no fields or one
`options` record. Nested commands are outside this design.

At runtime distinguish `UnknownCommand`, `UnknownOption`, `MissingValue`,
`MissingArgument`, `UnexpectedArgument`, `RepeatedOption`, `InvalidValue`
and `InvalidRecord`. For `['--port', 'abc']` report `InvalidValue` at
index 1 with `--port expects int32`. For a missing argument or bad
environment setting the index is absent. Never echo environment contents.
No partly constructed record escapes.

## Implementation notes

Generate a typed decoder per concrete schema in Sigil using the field
introspection available at compile time. Prototype enum dispatch and
construction with omitted defaults first. Where reflection cannot express
them, specify a narrow derivation hook before implementing it. Keep scanning
and diagnostics shared between specializations. No grammar change to `main`.

## Performance and memory

Scan once with generated option dispatch. Target linear work in input bytes
plus fields and returned list elements, with one presence bit per field
and storage for selected values. Benchmark schema generation, binary size,
parse time and peak RSS for 5 and 100 fields, 10,000 tags and early help
against handwritten parsing under `tests/benchmarks/`, both build modes.
Double the tag count to catch quadratic list construction.

## Alternatives considered and decisions

A builder would duplicate the schema and make applications retain typed
handles. Select only the declarative interface. Allow explicit argument
lists for deterministic tests. Subcommands, defaults, repeated arguments
and opt-in environment fallback belong in the first contract. Defer shell
completion, option clusters and application-defined spelling attributes.
Dropping all aliases on a collision breaks existing scripts after a simple
append. Explicit annotations could preserve arbitrary aliases even across
reordering, but introduce field syntax for a need covered here by ordered
inference and compatibility tests.

## Validation

Compile examples in synchronous and asynchronous entry points, exercise
empty inputs, Unicode, negative numbers, aliases, missing values, terminators,
help precedence, invalid environment values and invariant failures. Compare
both compilers on the same argv fixtures. Verify the library writes nothing
and a caller can independently select stdout, stderr and exit status.

Check a schema before and after appending a colliding option. Both
versions must accept the original short form, the new field has only its
long form, and the new help must show exactly one owner. Include `-h`,
single-letter collisions, independent commands and an intentional reorder
that a compatibility snapshot must flag.

## Revision history

### Update — 2026-12-28

- Replaced the parser builder with a declarative record or command enum. Added
  defaults, repeatable options and opt-in environment lookup.
- Preserved the first declared short alias when adding a colliding field. Later owners
  use the long spelling and receive a lint warning.
- Indexed the proposal under `system`, `toolchain` and recorded prerequisites for
  implementation planning.
- Kept domain errors in example helpers and propagated them through
  `Result[None, Error]` in `main` to use a supported entry point.

### Update — 2026-12-29

- Accepted typed command-line options. Existing argument parsing is unchanged.
