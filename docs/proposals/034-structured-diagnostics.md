---
sep: 034
status: implemented
proposed: 2026-09-22
approved: 2026-09-23
implemented: 2026-12-17
superseded-by:
---
# Structured Type Diagnostics

> **Status:** implemented. The CLI exposes a stable JSON diagnostics envelope
> with codes, notes, help, and end spans, and human-readable type errors.
> Structured fix edits wait for a v2 schema.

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
| `stage` | `lexer`, `parser`, or `analyzer` |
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

Human-readable output shows the source line, an underline under the reported
token, and note and help text when the analyzer has them.

## Semantics

Type diagnostics use stable codes and preserve the distinction between source
location, expectation, value provenance, and suggested action. The initial
type-oriented codes are:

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
| `E0320` | `match` does not cover every member of a union or `Option` subject ([SEP-043](043-union-type-patterns.md)) |
| `E0321` | Match arm can never match ([SEP-043](043-union-type-patterns.md)) |
| `E0322` | Type is not a member of the subject ([SEP-043](043-union-type-patterns.md)) |
| `E0323` | Type test on a subject that is not a union or `Option` ([SEP-043](043-union-type-patterns.md)) |
| `E0324` | Ambiguous union member pattern ([SEP-043](043-union-type-patterns.md)) |
| `E0325` | Union with class members related by inheritance ([SEP-043](043-union-type-patterns.md)) |
| `E0326` | `yield` outside a generator body (top level, lambda, `finally`, `async fn`), a generator without an `Iterator[T]` return type, or `Iterator[None]` ([SEP-041](041-generators-and-yield.md)) |
| `E0327` | A generator returns a value ([SEP-041](041-generators-and-yield.md)) |
| `E0328` | A generator declares effects, calls a blocking function, or yields inside a `handle` ([SEP-041](041-generators-and-yield.md)) |
| `E0329` | Type is not sendable between workers ([SEP-045](045-workers-and-isolates.md)) |
| `E0330` | Worker entry is not a top-level function with one parameter ([SEP-045](045-workers-and-isolates.md)) |
| `E0331` | Worker entry has a user effect ([SEP-045](045-workers-and-isolates.md)) |
| `E0332` | Invalid `extern 'C'` declaration form ([SEP-038](038-ffi.md)) |
| `E0333` | Type cannot cross the C boundary ([SEP-038](038-ffi.md)) |
| `E0334` | Invalid argument of a variadic C call ([SEP-038](038-ffi.md)) |
| `E0335` | C symbol declared with conflicting signatures ([SEP-038](038-ffi.md)) |
| `E0336` | Effects on an extern or C export ([SEP-038](038-ffi.md)) |
| `E0337` | Variadic extern, or extern with a callback parameter, used as a value ([SEP-038](038-ffi.md)) |
| `E0338` | C pointer stored in a collection, field, or other value ([SEP-038](038-ffi.md)) |
| `E0339` | Local module or folder has the name of a dependency ([SEP-039](039-package-manager.md)) |
| `E0340` | Package version or source conflict ([SEP-039](039-package-manager.md)) |
| `E0341` | Import of a package that is not a declared dependency ([SEP-039](039-package-manager.md)) |
| `E0342` | Imported package is not available: not fetched, or a registry version with no index ([SEP-039](039-package-manager.md)) |
| `E0343` | Invalid dependency declaration, lock file, or script block ([SEP-039](039-package-manager.md)) |
| `E0344` | `by` argument of `map.contains` is not the literal `'key'` or `'value'` ([SEP-009](009-collections.md#map-operations)) |
| `E0345` | Package source URL refused: `http://` or `git://`, or credentials, a query or a fragment in the URL ([SEP-039](039-package-manager.md)) |
| `E0346` | stdio mode of `process.start` is not the literal `'inherit'`, `'pipe'`, or `'null'` ([SEP-044](044-process.md#starting-a-child)) |
| `E0350` | Invalid C callback type or argument ([SEP-038](038-ffi.md#callbacks)) |
| `E0351` | C callback with effects, or async ([SEP-038](038-ffi.md#callbacks)) |
| `E0352` | Invalid `@repr(C)` record ([SEP-038](038-ffi.md#c-structs)) |
| `E0353` | C pointer access outside an `unsafe:` block ([SEP-038](038-ffi.md#pointers)) |
| `E0354` | C pointer access to a non-C type, or invalid `ptr[T](...)` ([SEP-038](038-ffi.md#pointers)) |

The first mention of a type is fully printed. Repeated long types may be
abbreviated. Human-readable notes point to declaration sites when available,
and help text must be actionable without requiring users to infer the
compiler's intent. Analyzer errors receive codes at their source; uncategorized
errors may continue to use legacy codes while coverage advances.

Row types use `E0301` for a value that is not a record, `E0302` and `E0303`
for missing and mismatched fields, `E0308` for reading a field the row does
not list, and `E0310`-`E0314` for the row-specific errors. The remaining codes
may be adopted incrementally as analyzer errors gain stable categories.

Effect and linear diagnostics are separate follow-up work. Their code ranges
must integrate with this format after SEP 022 and SEP 025 are implemented; this
SEP does not prematurely specify behavior for reserved features.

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
- Row, effect, and linear codes must not be reported as implemented before
  their underlying language features exist.

## Open questions

- Exact assignment of codes for future analyzer error categories.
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
- E0305 for interpolating a class without `to_string()`.
- E0306 and E0307 for builtin calls (`Ok`, `Err`, `len`, `range`, `abs`,
  `min`, `max`, builtin methods) and `super(...)` arguments.
- E0301-E0303, E0308 and E0310-E0314 for row types (SEP 030).
- E0326-E0328 for generator rules (SEP 041).
- E0332-E0338 for `extern 'C'` declarations, variadic C calls, C symbols,
  and C pointers, and E0350-E0354 for C callbacks, C structs and `unsafe:` (SEP 038).
- E0339-E0343 and E0345 for package dependencies (SEP 039).
- E0344 for the `by` argument of `map.contains` (SEP 009).
- E0346 for the stdio modes of `process.start` (SEP 044).

Junction, effect, and other uncategorized errors keep the legacy `semantic`
and `type-mismatch` codes, as this SEP allows. Deferred by design: effect and
linear codes wait for SEP 022 and SEP 025, and structured fix edits wait for
`sigilc.diagnostics/2`.

## See also

- [Effects](022-effects.md)
- [Linear and Affine Values](025-linear-types.md)
- [Language reference](../lang/README.md)
- [SEP index](README.md#sep-index)
