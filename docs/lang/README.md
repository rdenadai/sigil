# Sigil Language

This directory is the language reference. Read sections in numeric order.
Examples use Sigil syntax directly; each page declares its compiler status.
The normative grammar lives in `src/parser/sigil.ebnf` and describes the full
language surface, including syntax not implemented by the current compiler.

## Status

| Status | Meaning |
|---|---|
| implemented | Syntax and the documented compiler stages are implemented |
| parser-only | Syntax parses, but analyzer, codegen, or runtime work remains |
| reserved | Lexer reserves the vocabulary; parser rejects the feature |
| proposed | Syntax and semantics are defined direction, not compiler support |

## Structure

- `01-basics/`: source layout, values, bindings, operators, control flow, functions.
- `02-intermediate/`: collections, ranges, pipes, classes, modules, decorators, match.
- `03-advanced/`: records, protocols, Result, custom literals, junctions.
- `04-expert/`: effects, async, regions, linear usage, reload, macros.

## Reading order

Read feature pages by their numeric prefix. The section directories group the
pages by difficulty. Prefixes preserve one order across most sections; prefix
`20` is shared by the final advanced page (`20-generics.md`) and the first
expert page (`20-effects.md`), so the directory disambiguates those features.

| Range | Section |
|---|---|
| `01`-`07` | Basics |
| `08`-`14` | Intermediate |
| `15`-`20` | Advanced |
| `20`-`25` | Expert |

Each section `README.md` is an index, not a numbered language feature.

## Support stages

| Stage | Meaning |
|---|---|
| lexer | Tokens and literals are recognized |
| parser | The syntax produces an AST |
| analyzer | Names, types, effects, and context rules are checked |
| codegen | The AST lowers to executable representation |
| runtime | Runtime behavior is available |

Feature pages use the status above to describe current support. A feature can
be present in the normative EBNF while still being `reserved` or `proposed`.

## References

- Normative language grammar: `src/parser/sigil.ebnf`.
- Runnable syntax examples: `docs/examples/`.
- Project implementation status: the status block on each feature page.

## Current pipeline coverage

The native backend compiles a meaningful subset of the language:

- Lexer, parser, analyzer, and LLVM IR generation for primitives, tuples,
  arrays, lists, sets, and maps.
- Records, including generic specialization, hashing, and structural equality.
- Classes with single and multiple inheritance, C3 linearization, abstract
  classes, abstract methods, cooperative `super`, and managed destruction.
- Protocols with structural conformance, associated-type inference, generic
  bounds, dynamic witness dispatch, and field read/write dispatch.
- Generic functions, classes, records, and protocol-bounded type parameters.
- Control flow: `if`, `else if`, `else`, ternary, `loop`, `break`,
  `continue`, and `for` over ranges, arrays, lists, sets, and strings.
- Builtins: `print`, `input`, `len`, `abs`, `min`, `max`, `range`, `assert`.

Examples marked `reserved` or `proposed` are language-design examples, not
parser input. Status blocks on each feature page describe the per-feature
pipeline coverage.
