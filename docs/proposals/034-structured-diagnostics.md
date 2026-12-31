---
sep: 034
status: implemented
proposed: 2026-09-22
approved: 2026-09-23
implemented: 2026-12-17
superseded-by:
categories: [toolchain, errors]
depends-on: []
related: [035, 036]
---
# Structured Type Diagnostics

> **Status:** implemented. The CLI exposes a stable JSON diagnostics envelope
> with codes, notes, help, and end spans, and human-readable type errors.
> Structured fix edits wait for a v2 schema.

**Guide:** [Reading Compiler Errors](../lang/tools/errors.md).

## Motivation

Type errors should explain the expected type, the found type, why the
expectation exists, and how to fix the source. This is especially important for
records, protocols, generics, and future structural record types.

## Syntax

No language syntax changes. Human-readable diagnostics use the existing source
location model:

```text
error[E0300]: type mismatch
  ┌─ src/main.sl:8:7
  │
8 │ greet(42)
  │       ^^ expected `{ name: string, ... }`, found `int32`
  │
  = note: `greet` requires a record with a `name: string` field
  = help: pass a record with that field
```

Machine-readable output continues to use `sigilc.diagnostics/1`, defined by
`src/diagnostics.py`. Each diagnostic has these keys:

| Key | Value |
|---|---|
| `stage` | `lexer`, `parser`, `analyzer`, `lint`, or `verify` |
| `severity` | `error` or `warning` |
| `code` | stable code such as `E0300`, a legacy code, or null |
| `message` | human message |
| `file`, `line`, `column` | start of the span; line and column are 1-based |
| `endLine`, `endColumn` | end of the span; `endColumn` is exclusive |
| `note` | note text, or null |
| `help` | help text, or null |

The envelope's `file` is the entry's bare name, and a diagnostic's `file` is
that name for the entry and the module's path from the module root for an
imported module: the entry's folder, or the folder of `sigil.toml` in a project.
Standard modules are `<std>/...`. The envelope does not depend on the working
directory, because the editor runs `sigilc --check --format=json` from any
folder. Text output in a project and `sigil test` name files by their path from
the working directory instead.

`note` and `help` were added to v1 as optional fields, and `endLine` and
`endColumn` now carry values where they used to be always null. These are
additive changes, so the schema id stays `sigilc.diagnostics/1`. Clients must
ignore keys they do not know and treat a missing optional key as null.
Location keys are null when the compiler does not know them. The span covers
the token the error is reported at; lexer errors have no end.

Structured fix edits are not part of v1. They need a new schema version,
`sigilc.diagnostics/2`, when the compiler starts to produce them.

Human-readable output shows the source line, also of an imported module, an
underline under the reported token, and note and help text when the analyzer has them.

## Semantics

Diagnostics use stable codes and preserve the distinction between source
location, expectation, value provenance, and suggested action. Every analyzer
error has one code. A code names a kind of mistake, not a place in the
compiler, so many checks share one. The list lives in
`src/diagnostic_codes.py`, and a test keeps this table equal to it. E0347-E0349
are reserved for SEP-044 and E0355-E0359 for SEP-038. The codes are:

| Code | Meaning |
|---|---|
| `E0300` | General type mismatch |
| `E0301` | Row type mismatch |
| `E0302` | Missing required field |
| `E0303` | Record field type mismatch |
| `E0304` | Generic bound not satisfied |
| `E0305` | Protocol not satisfied |
| `E0306` | Wrong number of arguments |
| `E0307` | Wrong argument type |
| `E0308` | Record field not found |
| `E0309` | Cold `Task` discarded as an expression statement ([SEP-023](023-async-await.md)) |
| `E0310` | Record has a field that a closed row type does not list ([SEP-030](030-row-polymorphism.md)) |
| `E0311` | Invalid row type ([SEP-030](030-row-polymorphism.md)) |
| `E0312` | Row type in an unsupported position ([SEP-030](030-row-polymorphism.md)) |
| `E0313` | Type test on a row value ([SEP-030](030-row-polymorphism.md)) |
| `E0314` | Invalid row tail ([SEP-030](030-row-polymorphism.md)) |
| `E0320` | `match` leaves out a case that a pattern can name ([SEP-043](043-union-type-patterns.md)) |
| `E0321` | Match arm can never match ([SEP-043](043-union-type-patterns.md)) |
| `E0322` | Type is not a member of the subject ([SEP-043](043-union-type-patterns.md)) |
| `E0323` | Type test on a subject that is not a union, `Option`, or protocol value ([SEP-043](043-union-type-patterns.md)) |
| `E0324` | Ambiguous union member pattern ([SEP-043](043-union-type-patterns.md)) |
| `E0325` | Union with members that a test cannot tell apart ([SEP-043](043-union-type-patterns.md)) |
| `E0326` | `yield` outside a generator body (top level, lambda, `finally`, `async fn`), a generator without an `Iterator[T]` return type, or `Iterator[None]` ([SEP-041](041-generators-and-yield.md)) |
| `E0327` | A generator returns a value ([SEP-041](041-generators-and-yield.md)) |
| `E0328` | A generator declares effects, calls a blocking function, or yields inside a `handle` ([SEP-041](041-generators-and-yield.md)) |
| `E0329` | Type is not sendable between workers ([SEP-045](045-workers-and-isolates.md)) |
| `E0330` | Worker entry is not the name of a top-level function ([SEP-045](045-workers-and-isolates.md)) |
| `E0331` | Worker entry has a user effect ([SEP-045](045-workers-and-isolates.md)) |
| `E0332` | Invalid `extern 'C'` declaration form ([SEP-038](038-ffi.md)) |
| `E0333` | Type cannot cross the C boundary ([SEP-038](038-ffi.md)) |
| `E0334` | Invalid argument of a variadic C call ([SEP-038](038-ffi.md)) |
| `E0335` | C symbol declared with conflicting signatures ([SEP-038](038-ffi.md)) |
| `E0336` | Effects on an extern or C export ([SEP-038](038-ffi.md)) |
| `E0337` | C function used as a value ([SEP-038](038-ffi.md)) |
| `E0338` | C pointer stored in a collection, field, or other value ([SEP-038](038-ffi.md)) |
| `E0339` | Local module or folder has the name of a dependency ([SEP-039](039-package-manager.md)) |
| `E0340` | Package version or source conflict ([SEP-039](039-package-manager.md)) |
| `E0341` | Import of a package that is not a declared dependency ([SEP-039](039-package-manager.md)) |
| `E0342` | Imported package is not available: not fetched, or a registry version with no index ([SEP-039](039-package-manager.md)) |
| `E0343` | Invalid dependency declaration, lock file, or script block ([SEP-039](039-package-manager.md)) |
| `E0344` | `by` argument of `map.contains` is not written as `MapPart.Key` or `MapPart.Value` ([SEP-009](009-collections.md#map-operations)) |
| `E0345` | Package source URL refused: `http://` or `git://`, or credentials, a query or a fragment in the URL ([SEP-039](039-package-manager.md)) |
| `E0350` | Invalid C callback type or argument ([SEP-038](038-ffi.md#callbacks)) |
| `E0351` | C callback with effects, or async ([SEP-038](038-ffi.md#callbacks)) |
| `E0352` | Invalid `@repr(C)` record ([SEP-038](038-ffi.md#c-structs)) |
| `E0353` | Call of a C function, or access to a C pointer, outside an `unsafe:` block ([SEP-038](038-ffi.md#calls-of-c-functions)) |
| `E0354` | C pointer access to a non-C type, or invalid `ptr[T](...)` ([SEP-038](038-ffi.md#pointers)) |
| `E0360` | Name declared twice: declaration, field, parameter, type parameter, binding, import, or test |
| `E0361` | Unknown name: variable, type, class, record, module, effect, or protocol bound |
| `E0362` | Unknown member of a class, protocol, module, builtin value, or effect |
| `E0363` | Invalid argument binding: unknown or repeated named argument, positional after named |
| `E0364` | Value is not callable |
| `E0365` | Invalid assignment target |
| `E0366` | Write to a constant, immutable, or captured binding ([SEP-002](002-variables.md)) |
| `E0367` | Initialization error: `=` on an initialized binding, `:=` on an uninitialized one, a field not initialized, or a field that a constructor uses before it has a value ([SEP-002](002-variables.md)) |
| `E0368` | Member not accessible here: private, static through an instance, or an instance member through its class ([SEP-012](012-classes.md)) |
| `E0369` | Return rule broken: a path without a return, or a wrong `main` or iterator-loop return type |
| `E0370` | `break`, `continue`, or `return` outside its construct or inside `finally` ([SEP-006](006-control-flow.md)) |
| `E0371` | Declaration or construct in a place it is not allowed |
| `E0372` | Invalid type arguments: wrong count, target not generic, or invalid type form ([SEP-021](021-generics.md)) |
| `E0373` | Type cannot be inferred ([SEP-021](021-generics.md)) |
| `E0374` | `async`, `await`, `spawn`, or `Task` misuse ([SEP-023](023-async-await.md)) |
| `E0375` | Effect misuse: unhandled effect, `resume` or `abort` outside a handler, effect not allowed ([SEP-022](022-effects.md)) |
| `E0376` | Pattern does not fit its subject ([SEP-015](015-match.md)) |
| `E0377` | Class inheritance, abstract method, or override rule broken ([SEP-012](012-classes.md)) |
| `E0378` | Invalid constructor ([SEP-012](012-classes.md)) |
| `E0379` | Recursive type or expansion with no finite size |
| `E0380` | Invalid constant value: literal out of range or malformed, or division by zero |
| `E0381` | Construct the compiler does not support |
| `E0382` | Junction rule broken ([SEP-019](019-junctions.md)) |
| `E0383` | Invalid numeric literal suffix declaration or use ([SEP-020](020-custom-numeric-literals.md)) |
| `E0384` | Invalid decorator ([SEP-014](014-decorators.md)) |
| `E0385` | Invalid pipe stage ([SEP-011](011-pipe.md)) |
| `E0386` | Invalid protocol member declaration ([SEP-017](017-protocols.md)) |
| `E0387` | Module cannot be loaded or imported ([SEP-013](013-modules.md)) |
| `E0388` | Text after the end of a statement on the same line ([SEP-001](001-comments-and-layout.md)) |
| `E0389` | Indented lines where no block can start ([SEP-001](001-comments-and-layout.md)) |
| `E0390` | A function declared `pure` has an effect ([SEP-046](046-pure-functions.md)) |
| `E0391` | A function declared `pure` changes a value that its caller can see ([SEP-046](046-pure-functions.md)) |
| `E0392` | A function declared `pure` reads a module variable that can change ([SEP-046](046-pure-functions.md)) |
| `E0393` | A function, override or method is not pure where a pure one is required ([SEP-046](046-pure-functions.md)) |
| `E0394` | A `linear` variable is not finished on a path ([SEP-025](025-linear-types.md)) |
| `E0395` | Wrong use of a `linear` or `affine` variable: after its end, by a second name, or where no path can be followed ([SEP-025](025-linear-types.md)) |
| `E0396` | Test parameter without a builtin generator ([SEP-054](054-property-based-testing.md#generators)) |
| `E0397` | Matrix literal with rows of different shapes, a spread, or too many dimensions ([SEP-059](059-numeric-matrices.md)) |
| `E0398` | Matrix operands with shapes that do not fit together ([SEP-059](059-numeric-matrices.md)) |
| `E0399` | Mistake in the pattern of `regex.compile` ([SEP-073](073-regular-expressions.md#making-a-pattern)) |
| `E0400` | Contract clause or refinement type that is not allowed ([SEP-047](047-design-by-contract.md)) |
| `E0401` | Constant value that breaks a contract or the condition of a refinement type ([SEP-047](047-design-by-contract.md)) |
| `E0405` | Value that `comptime` needs is not known at compile time ([SEP-051](051-compile-time-execution.md)) |
| `E0406` | Operand of `comptime` has an effect ([SEP-051](051-compile-time-execution.md)) |
| `E0407` | Result of `comptime` has a type that cannot be embedded ([SEP-051](051-compile-time-execution.md)) |
| `E0408` | Evaluation at compile time failed: a trap or a failed `assert` ([SEP-051](051-compile-time-execution.md)) |
| `E0409` | Evaluation at compile time exceeds a limit of time, memory, stack or size ([SEP-051](051-compile-time-execution.md)) |
| `E0410` | Protocol that `@derive` cannot give a type ([SEP-058](058-core-protocols.md#deriving)) |
| `E0411` | Core method that would end its object ([SEP-058](058-core-protocols.md#rules-for-a-class)) |
| `E0415` | Source nests too deeply ([SEP-034](034-structured-diagnostics.md#nesting-limit)) |
| `E0425` | Contract, refinement or possible trap that `--verify` could not prove ([SEP-055](055-static-verification.md)) |
| `E0426` | Limit of the solver reached before `--verify` could decide ([SEP-055](055-static-verification.md)) |
| `E0427` | Code that `--verify` does not model ([SEP-055](055-static-verification.md)) |
| `E0428` | Clauses that contradict each other ([SEP-055](055-static-verification.md)) |
| `E0429` | Solver for `--verify` missing or failed ([SEP-055](055-static-verification.md)) |
| `E0430` | `try` or `resume` inside the computation of a `handle` ([SEP-022](022-effects.md#computations)) |
| `E0431` | Function with effects called for each member of a junction ([SEP-019](019-junctions.md#effects)) |
| `E0432` | Function without a `decreases` in a recursion with one ([SEP-055](055-static-verification.md#termination)) |
| `E0433` | `decreases` of a function that does not call itself ([SEP-055](055-static-verification.md#termination)) |
| `E0435` | Variant with a result type that is not allowed, or in a place that cannot use it ([SEP-050](050-gadts.md)) |
| `E0436` | Lemma, or use of one, that is not allowed ([SEP-055](055-static-verification.md)) |
| `E0437` | Discarded `Result` ([SEP-018](018-result-and-try.md#discarded-results)) |
| `E0438` | A dotted name where a record literal takes a plain name ([SEP-013](013-modules.md)) |
| `E0439` | Injection graph or provider that is not allowed ([SEP-123](123-dependency-injection-and-managed-resources.md)) |
| `E0440` | Provider failure that a consumer cannot return ([SEP-123](123-dependency-injection-and-managed-resources.md)) |
| `E0441` | Borrowed resource that may outlive its release ([SEP-123](123-dependency-injection-and-managed-resources.md)) |

The first mention of a type is fully printed. Repeated long types may be
abbreviated. Human-readable notes point to declaration sites when available,
and help text must be actionable without requiring users to infer the
compiler's intent. Analyzer errors receive codes at their source: the analyzer's
error helper requires one, and a test checks every call. Among lexer and parser
errors only `E0388`, `E0389`, `E0397` and `E0415` have a code; the others keep the
one-line `Error: ...` text form.

Row types use `E0301` for a value that is not a record, `E0302` and `E0303`
for missing and mismatched fields, `E0308` for reading a field the row does
not list, and `E0310`-`E0314` for the row-specific errors.

Effect errors use `E0375`. `linear` and `affine` variables use `E0394` for a
path that leaves the value open, and `E0395` for every other misuse. The note
names the declaration and the place that finished the variable, and the help
names the methods and functions that can finish it.

### Nesting limit

The syntax tree of a statement can be 2000 nodes deep. Beyond that the parser
reports `E0415` at the node that is too deep, so no later stage runs out of
stack and the editor always gets its envelope. The limit covers expressions,
types, patterns and blocks. One level of a construct takes from one to four
nodes, so 500 levels of any construct fit.

A chain such as `a + b + c` is as deep as it is long, because each operator
holds the ones before it: 1900 terms fit. Elements, arguments, statements and
`else if` branches stand side by side and have no limit.

## Alternatives considered

- Replace stable codes with message matching. Rejected because editor and CI
  integrations need a stable machine-facing identifier.
- Put all context into one message string. Rejected because notes and help are
  distinct concepts even though the current JSON schema does not represent
  them yet.

## Examples

```text
= note: `greet` accepts a record with a `name: string` field
= help: pass a record that contains `name`
```

The JSON envelope carries the same text in its `note` and `help` keys.

## Edge cases

- A diagnostic without a source span must remain serializable in JSON.
- Stable codes must not depend on the wording of the human message.
- Row and effect codes must not be reported as implemented before their
  underlying language features exist.

## Deferred

- The shape of structured fix edits for `sigilc.diagnostics/2`. They are
  left for that version because nothing produces them yet.

## Status

Implemented. The JSON envelope remains `sigilc.diagnostics/1`, with the
optional `note` and `help` keys and filled `endLine` and `endColumn`. The
analyzer assigns E0300 and E0302-E0308 to general mismatches, record fields,
generic bounds, protocol conformance, and call arguments. Text output renders
coded errors with the source line, an underline under the token, and notes and
help. Notes name the declaration that sets the expectation.

Coded errors include:

- E0300 for Option operators (`?.`, `??`), list spreads, and loops over
  values that are not iterable.
- E0302 and E0308 for record fields in every path: literals, field reads,
  field writes, destructuring, and match patterns.
- E0300 for interpolating or casting to `string` a value without a text, and
  E0307 for printing one.
- E0306 and E0307 for builtin calls (`Ok`, `Err`, `len`, `range`, `abs`,
  `min`, `max`, builtin methods) and `super(...)` arguments.
- E0301-E0303, E0308 and E0310-E0314 for row types (SEP 030).
- E0326-E0328 for generator rules (SEP 041).
- E0332-E0338 for `extern 'C'` declarations, variadic C calls, C symbols,
  and C pointers, and E0350-E0354 for C callbacks, C structs and `unsafe:` (SEP 038).
- E0339-E0343 and E0345 for package dependencies (SEP 039).
- E0344 for the `by` argument of `map.contains` (SEP 009).
- E0360-E0387 for every other analyzer error, grouped by kind of mistake,
  and E0387 for modules that cannot be loaded or imported.
- E0388 for text after the end of a statement, the first parser error with a code.
- E0389 for indented lines where no block can start.
- E0390-E0393 for `pure` functions and `& {}` types (SEP 046).
- E0394 and E0395 for `linear` and `affine` variables (SEP 025).
- E0396 for a test parameter without a builtin generator (SEP 054).
- E0397 for a matrix literal without one shape, and E0398 for two shapes that do
  not fit together (SEP 059).
- E0399 for a pattern of `std.formats.regex` (SEP 073).
- E0400 and E0401 for contracts (SEP 047) and refinement types (SEP 048).
- E0405-E0409 for `comptime` expressions (SEP 051).
- E0410 and E0411 for `@derive` and the methods of the core protocols (SEP 058).
- E0415 for source that nests too deeply, from the parser.
- E0425-E0429 for `--verify` (SEP 055), in the stage `verify`. All but E0429 are warnings,
  or errors in strict code.
- E0430 for `try` and `resume` in the computation of a `handle` (SEP 022), E0431 for
  effects in a call on a junction (SEP 019).
- E0432 and E0433 for `decreases` of a function (SEP 055).

Every analyzer error now has a code, so text output always uses the
`error[E....]` form with the source line. The JSON `code` falls back to the
legacy `semantic` or `type-mismatch` only for an analyzer exception raised
without a code, which the compiler no longer does; text output renders such an
error in the same `error[...]` form. Errors of `sigil publish` have no code and
keep the `Error: ...` line. A call with too few arguments names the callee and
the missing parameters: `'get' expects 2 arguments, got 1: missing 'default'`.
Deferred by design: structured fix edits wait for `sigilc.diagnostics/2`.

## See also

- [Effects](022-effects.md)
- [Linear and Affine Values](025-linear-types.md)
- [Language reference](../lang/README.md)
- [SEP index](README.md#sep-index)

## Revision history

### Update — 2026-12-28

- Linked structured diagnostics to the formatter and linter for tooling compatibility.

### Update — 2026-12-30

- Renamed the open question about fix edits to deferred work.
- Gave a dotted name in a record literal its own code, `E0438`. It used `E0388`, which means text after the end
  of a statement. Tools that match the old code for this error have to match the new one.

### Update — 2026-12-31

- Added `E0439`, `E0440` and `E0441` for dependency injection (SEP-123). No existing code changed.
