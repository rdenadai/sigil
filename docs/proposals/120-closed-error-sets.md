---
sep: 120
status: implemented
proposed: 2026-12-28
approved: 2026-12-29
implemented: 2026-12-31
superseded-by:
categories: [errors, type-system]
depends-on: [018, 043]
related: [049, 061, 119]
---

# Closed Error Sets

> **Status:** implemented on 2026-12-31. The [example](../examples/03-advanced/16m-closed-error-sets.sl)
> and the native tests cover the contract.

**Guide:** [Result and `try`](../lang/03-advanced/03-result.md#several-types-of-error). **Example:** [`16m-closed-error-sets.sl`](../examples/03-advanced/16m-closed-error-sets.sl).

## Motivation

A configuration loader can fail while reading a file or interpreting its
contents. The caller may retry the read or ask the user to fix the file.
With `Result[T, Error]`, a new failure type can reach an existing fallback
silently. A caller that handles every known failure should be able to ask the
compiler to flag a newly introduced case.

## Error contracts

Document and test `Result[T, Union[E1, E2]]` as the contract for a finite set
of recoverable error types. Existing Sigil already supports this composition
in ordinary functions. This proposal specifies the guarantees callers may
rely on across functions and modules. It needs no new keyword or library type.

Use `Result[T, E]` for one failure type. Use a closed union when clients
should distinguish a known set of failure types. Keep `Result[T, Error]`
for open extension points where a fallback is part of the API. A nominal
enum remains useful when the same payload needs two distinct meanings.

## Complete examples

Save the following as `config.sl`. In an isolated directory put the three
bytes `abc` in `valid.txt`, create an empty `empty.txt` and leave
`missing.txt` absent. The program prints `abc`, `empty` and `io` on
successive lines. The last two calls exercise distinct failure paths.

```sigil
import std.files.fs as fs
from std.files.io import IoError

record ConfigError:
    message: string

fn parse(text: string) -> Result[string, ConfigError]:
    if text == '':
        return Err(ConfigError { message: 'empty' })
    return Ok(text)

fn load(path: string) -> Result[string, Union[IoError, ConfigError]]:
    let text = try fs.read_text(path)
    let value = try parse(text)
    return Ok(value)

fn report(path: string) -> None:
    match load(path):
        Ok(value) => print(value)
        Err(error) => print(match error:
            io: IoError => 'io'
            config: ConfigError => config.message
        )

fn main() -> None:
    report('valid.txt')
    report('empty.txt')
    report('missing.txt')
```

Once implemented, [SEP-119](119-union-type-syntax.md) will also allow
`Result[string, IoError | ConfigError]`. All rules here apply to the
bracket spelling independently of that proposal.

## Semantics

For an uncaught `try` of a `Result[S, F]` inside a function returning
`Result[T, U]`, apply existing assignment rules from `F` to `U`.

- On success, evaluate the operand once and yield its `S`. The caller may
  transform it into a different success type `T`.
- On failure, propagate the original payload once. Inject a concrete member
  into the destination union or widen a smaller union when every possible
  member is accepted. Preserve the active type even when its tag number
  differs in the destination. Later statements on that path do not run.
- Reject partial overlap. An open `Error` value does not prove membership
  in a particular closed set. Handle or explicitly translate remaining
  cases before propagating. A shared `message` field does not merge two
  distinct record types.
- A match on the extracted error follows ordinary union coverage. A
  wildcard deliberately accepts future cases. A guarded arm alone cannot
  establish coverage of a member. Covering `IoError` as a type is distinct
  from inspecting all variants of its `reason` field.
- The error slot keeps its ordinary type rules. No additional protocol
  bound is imposed. A closed list of member types containing an open
  protocol cannot guarantee a finite list of concrete implementations.

Adding a failure type to a public closed set can break exhaustive matches
and forwarding functions. Review that change as an API compatibility change.
Keep public signatures explicit. Existing catch, finally, cancellation and
effect handling rules continue to apply.

### Forwarding across a boundary

A caller may add its own failure while preserving both failures from
`load`. Insert the following definitions before `report` in the example.

```sigil
record PolicyError:
    message: string

fn checked(path: string) -> Result[string, Union[ConfigError, PolicyError, IoError]]:
    let text = try load(path)
    if text == 'blocked':
        return Err(PolicyError { message: 'denied' })
    return Ok(text)
```

Change `match load(path)` to `match checked(path)` and add
`policy: PolicyError => policy.message` to the inner match. The three
existing calls keep their output. A fourth call on a file containing exactly
`blocked` prints `denied`. Omitting `IoError` from the return type of
`checked` makes the forwarding step invalid even when a given file exists.

## Error handling

Change the return annotation of `load` to `Result[string, IoError]`.
The second `try` must fail analysis with E0300 because `ConfigError` cannot
propagate. With the original annotation, removing the `config` arm must
produce E0320 at the inner match and identify the missing `ConfigError`.
Neither case should reach code generation. An ignored result continues
to follow SEP-018, including E0437 for a bare fallible call.

## Implementation notes

Audit the assignment check in `src/analyzer/types/compatibility.py` and
the propagation conversion in `src/analyzer/expressions/conversions.py`.
Exercise the ordinary union conversion and match lowering before adding
compiler code. Preserve ownership of error payloads across early returns.
Document the closed and open alternatives together in the Result guide.
Keep the existing standard library signatures.

## Performance and memory

Use explicit `match` and reconstruction of the same destination result as
the baseline. Check for repeated calls, extra payload copies and allocation
on the success path. Propagation must not require conversion to a protocol
object or formatting an error message. Test owned strings under ASan in
ordinary and optimized native builds.

## Alternatives considered

An application-specific enum names each failure but requires wrapping
foreign errors. An open protocol supports plugins but loses exhaustiveness
over concrete types. A separate error-set declaration would duplicate union
membership and conversion rules.

## Design decisions

- Choose a closed set per signature. For example, a configuration loader
  can enumerate its failures, while a plugin host can keep an open
  `Error` contract for failures introduced by third parties.
- Declare exported error sets explicitly. Adding a failure requires a
  visible signature change and a review of callers that propagate the
  set or match it exhaustively.

## Validation

1. Run the file example normally and with optimization. Compare stdout
   byte for byte and verify both negative mutations with `--check`.
2. Forward `Union[A, C]` into `Union[A, B, C]` across modules. Exercise
   both errors and success. Reverse declaration order and verify payloads
   by type. Reject forwarding into `Union[A, B]`.
3. Compare a wildcard with a complete match after adding a member. Repeat
   through a generic forwarding function, a local catch and an async call.
   Count operand evaluation and cleanup on both paths.
4. Keep the open protocol example working. Check that unrelated records
   with identical fields remain distinguishable.

## Not included

No new propagation operator, automatic exception conversion, inferred
public error sets, changes to resource cleanup or mandatory stdlib migration.

## Delivery and references

Add guide examples and regression coverage for [SEP-018](018-result-and-try.md),
[SEP-043](043-union-type-patterns.md) and
[SEP-061](061-errors-of-the-standard-library.md). Compare the nominal
alternative in [SEP-049](049-sum-types.md). Track any gaps exposed by
validation separately from adoption of the convention.

## Revision history

### Update — 2026-12-29

- Added a forwarding example that widens a two-member set, preserves both
  incoming errors and demonstrates why dropping a member is rejected.
- Accepted the design on 2026-12-29 in the review of
  [PR #757](https://git.rdenadai.dev/rdenadai/sigil/pulls/757). Closed sets
  remain opt-in and work with bracket syntax independently of SEP-119.

### Update — 2026-12-31

- Marked the proposal implemented. The validation and performance items passed without a compiler
  change: `docs/examples/03-advanced/16m-closed-error-sets.sl` and
  `tests/e2e/test_native_closed_errors.py`, ordinary and optimized, with ASan.
- Recorded two existing rules that the validation met. A protocol cannot be a union member, so a
  closed list never contains an open protocol. A union does not convert to `Error` through `try`.
  Neither changes the contract.
- Compared the generated LLVM IR of `try` with an explicit match and reconstruction of a string
  result: one call of the operand, no allocation and no formatting on the success path, and fewer
  instructions than the explicit form. No compatibility impact.
