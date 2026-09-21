# Sigil Language

This directory is the language reference. Every feature page is a
Sigil Enhancement Proposal (SEP). The global index lives at
[`../SEP-INDEX.md`](../SEP-INDEX.md). New design ideas start in
[`../proposals/`](../proposals/README.md) before moving into a section
below on acceptance.

The normative grammar lives in `src/parser/sigil.ebnf` and describes
the full language surface, including syntax not implemented by the
current compiler.

## Status

Each page carries a frontmatter `status` and a matching `> **Status:**`
inline. The vocabulary is canonical across SEPs.

| Status | Meaning |
|---|---|
| `proposed` | Submitted; under review. No commitment to implement. |
| `accepted` | Design frozen; implementation in progress. |
| `partial` | Some pipeline stages work; the rest are tracked in the page body. |
| `implemented` | Lexer, parser, analyzer, codegen, and runtime are all in place. |
| `reserved` | Lexer reserves the vocabulary; parser rejects the feature. |
| `rejected` | Evaluated and intentionally not pursued. |
| `superseded` | Replaced by another SEP. |

## Structure

- `01-basics/`: source layout, values, bindings, operators, control flow, functions.
- `02-intermediate/`: collections, ranges, pipes, classes, modules, decorators, match.
- `03-advanced/`: records, protocols, Result, custom literals, junctions.
- `04-expert/`: effects, async, regions, linear usage, reload, macros.

## Reading order

Filenames use 3-digit prefixes (`001` to `027`) so the order is global
across sections. The directory groups pages by difficulty.

| Range | Section |
|---|---|
| `001`-`008` | Basics |
| `009`-`015` | Intermediate |
| `016`-`021` | Advanced |
| `022`-`027` | Expert |

Each section `README.md` is an index, not a numbered language feature.

## Support stages

| Stage | Meaning |
|---|---|
| lexer | Tokens and literals are recognized |
| parser | The syntax produces an AST |
| analyzer | Names, types, effects, and context rules are checked |
| codegen | The AST lowers to executable representation |
| runtime | Runtime behavior is available |

The page body describes per-stage coverage for `partial` SEPs. Pages at
`implemented` cover all five stages.

## References

- [SEP index](../SEP-INDEX.md)
- [Proposals directory](../proposals/README.md)
- Normative language grammar: `src/parser/sigil.ebnf`
- Runnable syntax examples: `docs/examples/`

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
