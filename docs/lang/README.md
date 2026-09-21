# Sigil Language Guide

This directory is the user-facing reference for Sigil. It describes behavior
available in the compiler pipeline and links to runnable examples under
[`docs/examples/`](../examples/README.md).

Language design history, incomplete features, reserved syntax, rejected ideas,
and implementation contracts live in [`docs/proposals/`](../proposals/README.md).
The SEP index is [`../SEP-INDEX.md`](../SEP-INDEX.md).

## Reading Guide

- [Basics](01-basics/README.md): source layout, values, bindings, operators,
  control flow, functions, and builtins.
- [Intermediate](02-intermediate/README.md): collections, ranges, pipes,
  classes, modules, decorators, and matching.
- [Advanced](03-advanced/README.md): records, protocols, Result, and generics.
- [Expert](04-expert/README.md): advanced features when their implementation is
  available.
- [Runnable examples](../examples/README.md): compiler examples, including
  strict xfails for features not yet complete.

## Documentation Rules

Pages here are not SEPs and have no SEP frontmatter or feature-status table.
Examples shown as Sigil code must be complete user programs and must execute in
the documentation test suite. Future or partial syntax belongs in a proposal,
not in this guide.

The normative grammar is `src/parser/sigil.ebnf`. It may contain reserved
syntax that is not yet documented as usable language behavior.
