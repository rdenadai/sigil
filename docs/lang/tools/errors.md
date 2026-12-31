# Reading Compiler Errors

**Status: implemented.** See [SEP-034](../../proposals/034-structured-diagnostics.md).

When a program breaks a rule of the language, the compiler names the rule, shows
the place, and often says how to fix it:

```sigil
fn main() -> None:
    let count: int32 = len('abc')
```

```text
error[E0300]: Cannot assign int64 to int32
  --> main.sl:2:9
   |
 2 |     let count: int32 = len('abc')
   |         ^^^^^
   = note: The declaration requires int32
   = help: Provide a value of type int32
```

- `E0300` is the code. It names a kind of mistake, so it stays the same when the
  wording changes.
- `main.sl:2:9` is the file, the line, and the column, counted from 1.
- `note` says where the rule comes from, and `help` how to continue. Not every
  error has them.

The compiler reports every error it finds in one run. Most syntax errors have no
code yet and print as `Error: ParserError: ...` with the line and the column.
Correct those first: the rest of the program is checked only when it can be
read.

## Common codes

| Code | Meaning | Where to read more |
|---|---|---|
| `E0300` | a value has the wrong type | [Values](../01-basics/03-values.md), [Casts](../01-basics/09-casts.md) |
| `E0307` | a built-in does not accept this argument, such as `print` of an `Option` | [Built-ins](../01-basics/08-builtins.md) |
| `E0309` | an async call whose Task nobody awaits or spawns | [Async](../04-expert/02-async.md) |
| `E0320` | a `match` leaves out a case, which the message names | [Match](../02-intermediate/07-match.md#match-a-union-member) |
| `E0361` | an unknown name | [Modules](../02-intermediate/05-modules.md) |
| `E0366` | a write to a constant | [Bindings](../01-basics/02-bindings.md) |
| `E0367` | `=` where `:=` is needed, or the reverse; a constructor uses a field without a value | [Bindings](../01-basics/02-bindings.md), [Classes](../02-intermediate/04-classes.md) |
| `E0374` | a blocking or misplaced call in async code | [Async](../04-expert/02-async.md#names-and-blocking-calls) |
| `E0376` | a pattern that does not fit, or a `match` that needs a last `_` arm, as one on a number does | [Match](../02-intermediate/07-match.md) |
| `E0381` | a construct the compiler does not support | the message says which |
| `E0387` | a module that cannot be found or imported | [Modules](../02-intermediate/05-modules.md) |
| `E0388` | text after the end of a statement | [Layout](../01-basics/01-layout.md) |
| `E0389` | indented lines where no block can start | [Layout](../01-basics/01-layout.md) |
| `E0390` to `E0393` | a `pure` function that is not pure | [Pure functions](../04-expert/12-pure-functions.md) |
| `E0394`, `E0395` | a `linear` variable that a path leaves open, and a wrong use of a `linear` or `affine` one | [Linear and affine](../04-expert/13-linear-and-affine.md) |
| `E0397` | a matrix literal whose rows differ in shape | [Matrices](../02-intermediate/11-matrices.md) |
| `E0398` | matrix shapes that do not fit together | [Matrices](../02-intermediate/11-matrices.md#arithmetic) |
| `E0399` | a mistake in the pattern of `regex.compile` | [`std.formats.regex`](../std/formats/regex.md) |
| `E0400`, `E0401` | a contract or refinement type that is not allowed, or a constant value that breaks one | [Contracts](../04-expert/14-contracts.md), [Refinement types](../04-expert/15-refinement-types.md) |
| `E0405` to `E0409` | a `comptime` expression that cannot run, fails, or gives a value that cannot be kept | [Compile time](../04-expert/18-comptime.md) |
| `E0410` | a protocol that `@derive` cannot give, or a field without it | [Derived methods](../03-advanced/02-protocols.md#derived-methods) |
| `E0411` | `@finishes` on a method that the language calls, such as `equals` | make it an ordinary method |
| `E0415` | code that nests too deeply, such as a sum of 2000 terms | give a part of it a name |
| `E0425` to `E0429` | what `--verify` could not prove or check | [Static verification](../04-expert/17-static-verification.md) |
| `E0430` | `try` or `resume` in the expression that a `handle` runs | [Effects](../04-expert/01-effects.md#where-an-operation-can-stand) |
| `E0431` | a function with effects called for each member of a junction | [Junctions](../03-advanced/04-junctions.md#supported-operations-and-limits) |
| `E0432`, `E0433` | a recursion where one function has no `decreases`, or a `decreases` without a recursion | [Contracts](../04-expert/14-contracts.md#recursion) |
| `E0436` | a lemma, or a use of one, that is not allowed | [Static verification](../04-expert/17-static-verification.md#lemmas) |
| `E0438` | a dotted name in a record literal, which takes a plain name: import the type by name | [Modules](../02-intermediate/05-modules.md) |

[SEP-034](../../proposals/034-structured-diagnostics.md#semantics) lists every code.
Codes that start with `L` come from [`sigil lint`](linting.md).

## Errors for tools

`sigil check --format=json main.sl` prints the same errors as one JSON object,
for editors and CI. It creates no build files.

## Errors while a program runs

A program that hits an error at run time, such as an index out of range or a
failed `assert`, prints a message to stderr and exits with a status other than 0.
A broken [contract](../04-expert/14-contracts.md) also says who is wrong.
For failures that a program should handle, functions return a
[`Result`](../03-advanced/03-result.md) or an
[`Option`](../01-basics/03-values.md#optional-values).

[Tools](README.md)

Designed in: [SEP-034: Structured Type Diagnostics](../../proposals/034-structured-diagnostics.md).
