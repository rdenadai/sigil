---
sep: 119
status: implemented
proposed: 2026-12-28
approved: 2026-12-29
implemented: 2026-12-31
superseded-by:
categories: [type-system]
depends-on: [009]
related: [043, 049]
---

# Union Type Syntax

> **Status:** implemented on 2026-12-31 in the compiler written in Sigil, the
> default compiler. The Python compiler reads only `Union[...]`.

**Guide:** [Union types](../lang/03-advanced/01-records.md#union-types). **Example:** [`15j-union-syntax.sl`](../examples/03-advanced/15j-union-syntax.sl).

## Motivation

A caller reading `Result[Config, Union[IoError, ParseError]]` has to follow
two levels of brackets to find the possible failures. Writing
`Result[Config, IoError | ParseError]` puts the alternatives side by side.
The same notation helps with heterogeneous collections and record fields.

## Syntax

In a type position, `A | B` denotes exactly `Union[A, B]`. Both spellings
remain valid indefinitely. A chain of bars builds one union with all the
listed members. The spelling carries no information across a module boundary.

The following delta to [sigil.ebnf](../../src/parser/sigil.ebnf) keeps the
existing distinction between an ordinary return type and a parenthesized
effectful type. Replace the definitions of `type` and `plain_type` and add
the two member productions. Keep `effectful_type` and `function_return_type`.

```ebnf
type = type_member, { bar, type_member };
type_member = plain_member | effectful_type;
plain_type = plain_member, { bar, plain_member };
plain_member = [ type_qualifier ], base_type;
```

The existing `bar` token suffices. Generic application, qualification and
member qualifiers bind before the bar. Commas end the current type argument.
Thus `map[string, list[A] | B]` has two arguments. In a function declaration
`-> A | B & {Blocking}` the effect belongs to the function. Use the existing
parenthesized return form for a union containing an effectful callable.

Preserve the current choice between a type and a value in ambiguous contexts.
For `is` and `is not`, change only the identity alternative in the
comparison production. Keep the choice between a single type member and
a value expression.

```ebnf
identity_operator, ( type_member | bitwise_or_expression )
```

Write `Union[A, B]` explicitly there
when permitted. Likewise, a bar alone cannot turn an index into a generic
application. An explicit type argument already recognized as a type may use
the new syntax. Existing value expressions retain bitwise OR and pipeline
precedence. No general parenthesized type syntax is added.

## Complete examples

The output is `7` followed by `offline` on separate lines.

```sigil
fn show(value: int32 | string) -> string:
    return match value:
        n: int32 => `{n}`
        s: string => s

fn main() -> None:
    let values: list[Union[int32, string]] = [int32(7), 'offline']
    for value in values:
        print(show(value))
```

A loader can expose both file and configuration failures as
`Result[string, IoError | ConfigError]`. The equivalent signature today is
`Result[string, Union[IoError, ConfigError]]`. SEP-120 (Closed Error Sets)
describes how callers can handle both failures.

## Semantics

Resolve each member in source order and apply the existing `Union[...]`
rules to that sequence. For example, `A | Union[B, C]` has the same outcome
as `Union[A, Union[B, C]]`, including any diagnostic. Use the same rules for
duplicate members, generic substitution, normalization and tag selection.
The spelling does not change assignment, narrowing, exhaustiveness,
ownership, evaluation order or the distinction between `Option` and `Union`.

## Error handling

Reject a leading, repeated or trailing bar in a type. For
`let x: int32 | = 1`, report “expected a type after '|'” at the missing
operand before `=`. Recover at the declaration boundary. Report an unknown
member at its name. Keep the usual union diagnostics for an incompatible
assignment or missing match arm.

## Implementation notes

Update the normative grammar, parser and formatter together. Parse chains
iteratively. Preserve member spans and the source spelling for formatting,
then reuse the ordinary union representation for analysis and code generation.
Format one space on each side of an infix bar and preserve explicit
`Union[...]`. Do not rewrite existing files on format. Apply the same cases
to each supported frontend.

## Performance and memory

A chain of n members takes one parser pass and n member references. Compare
chains of 2, 8 and 64 members against the bracket form. Both spellings must
produce the same native layout and introduce no additional runtime operations.

## Alternatives considered

Keeping only the bracket form avoids a grammar change. Replacing it everywhere
would require a source migration. Supporting both lets libraries adopt the
short form incrementally.

## Design decisions

- Preserve both spellings in the formatter. Formatting a mixed file twice
  must leave each type in the spelling the author chose.
- Preserve expression disambiguation. A bar alone cannot switch a value
  expression to a type. Use the bracket form where the grammar requires it.

## Validation

- Parse parameters, returns, record fields, local annotations and nested
  generic arguments. Compare each with its bracket expansion.
- Mix spellings across an import and a generic call. Compare diagnostics,
  match coverage and output before and after optimization.
- Check malformed bars, omitted members, comments, formatter idempotence,
  `a | b`, `a |> f`, `items[i | j]` and function effect clauses.
- Run the example above and a two-error loader under both spellings.

## Not included

No new value operator, nominal sum type, implicit error propagation or ABI
change. Closed error sets can ship independently.

## Delivery and references

See [SEP-009](009-collections.md), [SEP-043](043-union-type-patterns.md),
and [SEP-049](049-sum-types.md).
The guide describes the syntax in [Records](../lang/03-advanced/01-records.md#union-types).
[`15j-union-syntax.sl`](../examples/03-advanced/15j-union-syntax.sl) covers it.

## Revision history

### Update — 2026-12-29

- Made the identity comparison rule explicit and documented the equivalent
  loader signature so this syntax can be reviewed independently of SEP-120.
- Accepted the design on 2026-12-29 in the review of
  [PR #756](https://git.rdenadai.dev/rdenadai/sigil/pulls/756). Existing
  programs keep their spelling and interpretation. Compiler support and
  formatter round-trip tests remain implementation work.

### Update — 2026-12-31

- Implemented in the compiler written in Sigil: grammar, parser, formatter and
  diagnostics. Status changed to `implemented`. The Python compiler, which gets
  no new syntax, rejects the bar. Existing programs keep their meaning.
- Brackets after a bare name stay an index or a junction call unless the bar
  union in them names a type of the language. This keeps the rule that a bar
  alone cannot turn an index into a generic application.
- A chain of bars parses into the node of `Union[...]`, so both spellings give
  the same object file for chains of 2, 8 and 64 members.
