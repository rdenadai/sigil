---
sep: 034
status: partial
proposed: 2026-09-22
approved: 2026-09-23
implemented:
superseded-by:
---
# Structured Type Diagnostics

> **Status:** partial. The CLI exposes a stable JSON diagnostics envelope and
> human-readable type errors; structured type codes are adopted incrementally.
> Notes, help, end spans, and fix edits are not in the JSON envelope yet.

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

Machine-readable output continues to use `sigilc.diagnostics/1`, already
defined by `src/diagnostics.py`. The current envelope contains stage, severity,
code, message, and source location fields. It does not yet contain structured
notes, help text, end spans, or fix edits; adding those fields requires a
versioned schema decision.

Human-readable output may show a source line, start-column underline, note, and
help text when the analyzer has reliable data. The JSON renderer does not add
fields for note or help, preserving the v1 envelope.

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

The first mention of a type is fully printed. Repeated long types may be
abbreviated. Human-readable notes point to declaration sites when available,
and help text must be actionable without requiring users to infer the
compiler's intent. Analyzer errors receive codes at their source; uncategorized
errors may continue to use legacy codes while coverage advances.

`E0301` is reserved until structural row types are implemented. The remaining
codes may be adopted incrementally as analyzer errors gain stable categories.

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

The human renderer may show these sections before the machine schema grows.

## Edge cases

- A diagnostic without a source span must remain serializable in JSON.
- Stable codes must not depend on the wording of the human message.
- Row, effect, and linear codes must not be reported as implemented before
  their underlying language features exist.

## Open questions

- Exact assignment of codes for future analyzer error categories.
- Whether fix suggestions should expose structured edits in a later diagnostics
  schema version.

## Status

The JSON envelope remains `sigilc.diagnostics/1`. The analyzer assigns the
initial E0300 and E0302-E0308 codes to general mismatches, record fields,
generic bounds, protocol conformance, and call arguments. E0301 remains reserved
for row types. Text output renders coded errors with source locations and
optional notes/help; uncategorized errors retain legacy rendering.

Coded errors include:

- E0300 for Option operators (`?.`, `??`), list spreads, and loops over
  values that are not iterable.
- E0302 and E0308 for record fields in every path: literals, field reads,
  field writes, destructuring, and match patterns. A record used before its
  declaration reports the same codes.
- E0305 for interpolating a class without `to_string()`.
- E0306 and E0307 for builtin calls (`Ok`, `Err`, `len`, `range`, `abs`,
  `min`, `max`, builtin methods) and `super(...)` arguments.

Junction, effect, and other uncategorized errors keep the legacy `semantic`
and `type-mismatch` codes.

Still missing: structured notes, help, end spans, and fix edits in JSON. The
v1 envelope does not carry them, and this SEP does not yet decide between a
new schema version and optional fields in v1.

## See also

- [Effects](022-effects.md)
- [Linear and Affine Values](025-linear-types.md)
- [Language reference](../lang/README.md)
- [SEP index](README.md#sep-index)
