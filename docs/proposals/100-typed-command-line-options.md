---
sep: 100
status: proposed
proposed: 2026-12-27
approved:
implemented:
superseded-by:
---

# Typed Command-Line Options

> **Status:** proposed. Answers [#729](https://git.rdenadai.dev/rdenadai/sigil/issues/729).

## Motivation

[SEP-057](057-program-arguments-and-environment.md) gives programs the original
argument list. Applications still have to interpret each option, parse its
value, report errors and keep help text in sync with the parser.

## Proposed interfaces

Add `std.system.cli`. A `Parser` owns the declarations. It returns handles for
reading the parsed values. A handle keeps its value type through parsing, so
an option of type `int32` has no second string-to-number conversion at the
call site.

| Candidate interface | Behavior |
| --- | --- |
| `cli.program(name, about='') -> Parser` | Start a declaration with a display name. |
| `parser.flag(name, short='', help='') -> Result[Flag, CliError]` | Declare a switch whose absence means false. |
| `parser.option[T: Parsable](name, short='', help='') -> Result[OptionKey[T], CliError]` | Declare an option taking one value. |
| `parser.argument[T: Parsable](name, help='') -> Result[ArgumentKey[T], CliError]` | Declare a required positional argument. |
| `parser.parse(args: list[string]) -> Result[Parsed, CliError]` | Return `Parsed.Values(Args)` or `Parsed.Help(string)`. |
| `args.flag(key: Flag) -> Result[bool, CliError]` | Read a declared switch. |
| `args.option[T](key: OptionKey[T]) -> Result[Option[T], CliError]` | Read an optional setting. |
| `args.argument[T](key: ArgumentKey[T]) -> Result[T, CliError]` | Read a required positional. |

`Parsable` is the protocol in [SEP-058](058-core-protocols.md). Start by
testing `string`, `int32`, `int64` and `float64`. The prototype must prove that
a parser can retain typed conversions through erased storage and recover the
value without exposing a cast in application code. If it cannot, reduce the
initial public surface to typed scalar declarations before asking for approval.

### Example

```sigil
import std.system.cli as cli
import std.system.env as env

fn main() -> Result[None, cli.CliError]:
    let program = cli.program('greet', about='Greet someone')
    let name = try program.argument[string]('name', help='Who to greet')
    let count = try program.option[int32]('count', short='n', help='Number of greetings')
    return match try program.parse(env.args()):
        Help { text } => show_help(text)
        Values { args } => greet(try args.argument(name), (try args.option(count)) ?? 1)

fn show_help(text: string) -> Result[None, cli.CliError]:
    print(text)
    return Ok(None)

fn greet(person: string, times: int32) -> Result[None, cli.CliError]:
    for _ in 0..times:
        print(`Hello, {person}`)
    return Ok(None)
```

## Semantics

Names omit the leading hyphens in declarations. Reserve `--help` and reject
duplicate long names, short aliases and positional names during declaration.
A parse consumes the provided list without modifying it. Positionals are read
in declaration order. Accept `--count 2`, `--count=2` and `-n 2`. The terminator
`--` makes the rest of the list positional. A numeric option can consume a
negative number. An option that expects a value reports it missing when the next
token is another declared option or the terminator. A literal beginning with
hyphens can be passed using `--name=value`. Reject repeats initially, including
one long and one short spelling of the same declared option.

Help is a successful outcome. Encountering `--help` in option position returns
help without requiring remaining positionals. Earlier syntax and conversion
errors still apply. Generate help in declaration order and keep it independent
of terminal capabilities. The caller decides where to print it and how to exit.

`CliError` includes a stable reason, a message, and an optional argument index
and spelling. Reasons distinguish invalid declarations, unknown options, missing
values, conversion errors, repeats, unexpected positionals and foreign handles.
Parsed values are independent of later changes to the parser. Reject handles from
another parser or from declarations added after this parse.

## Initial scope

Defer subcommands, short-option clustering, generated environment settings and
shell completions. Keep `env.args()` and the existing entry-point signatures.

## Validation

Check the public signatures with a compiled example for every supported scalar
type. Test empty arguments, Unicode, signed values, repeats, help ordering,
foreign handles and asynchronous entry points. Include a fixture checking stdout,
stderr and exit status separately.
