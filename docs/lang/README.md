# Sigil Language Guide

Sigil is a statically typed, compiled language with indentation-based blocks,
first-class functions, algebraic-style values, object-oriented features, and
LLVM native code generation.

This guide is organized as a progressive course. Read chapters in order if you
are learning Sigil; use each feature page as a compact reference when you
already know what you need. The guide covers the language design, including
features still being implemented. Feature pages state their status.

## Status

- **Implemented**: supported by the complete compiler pipeline. Start with the
  linked runnable example.
- **Partial**: some syntax or semantics work, but the feature is not complete.
- **Reserved**: design exists, but the compiler intentionally rejects it.
- **Proposed**: design is under discussion and may change.

Incomplete pages are intentionally useful: they explain the direction without
claiming that a program can use it today. SEP statuses also cover accepted,
rejected, and superseded designs. The matching SEP in
[`docs/proposals/`](../proposals/README.md) is the authoritative design.

## Run Your First Program

Install the prerequisites described in the root
[`README.md`](../../README.md), then compile one of the passing examples:

```sh
uv run sigil run docs/examples/01-basics/01-comments-and-layout.sl
```

The compiler produces native artifacts under `build/` and runs the resulting
program. Use `sigil check` when you only need lexing, parsing, and semantic
analysis; use `sigil run` when the example is marked `passing` and has complete
code generation. The canonical status is the
[example index](../examples/README.md).

`sigil build` compiles without running, and `sigil test` runs tests. Every
argument after the file in `sigil run` goes to the program. A file that starts
with `#!/usr/bin/env sigil` runs as a script, with or without the `.sl`
extension. `sigilc <file.sl> --run` and
`python -m src.main` still work; see the root README for every flag, link
flags, and `sigil.toml` projects.

`sigil fmt` rewrites files in the one canonical style; see
[Formatting Source Code](formatting.md).

`sigil lint` reports unused names, unreachable code, shadowed variables, and
duplicate `match` arms; see [Linting Source Code](linting.md).

When the compiler rejects a program, it prints a code such as `E0300`; see
[Reading Compiler Errors](errors.md).

## Build a Small Project

Follow the [temperature monitor tutorial](temperature-monitor.md) to turn one
conditional into a pipeline and then a sensor report that handles invalid data.
Each stage has its own source file, run command, and expected output.

## Learning Path

Use the chapters below to learn one feature at a time. Short examples show what
the code does; links to full programs let you run it without following the
project first.

1. [Basics](01-basics/README.md): write files, bind values, calculate, branch,
   loop, and define functions. These pages are the recommended starting path.
2. [Intermediate](02-intermediate/README.md): work with collections, ranges,
   pipelines, classes, modules, and patterns, and test your code. Read status
   blocks before using partial or reserved features.
3. [Advanced](03-advanced/README.md): model data with records, protocols,
   generics, and explicit success or failure values.
4. [Expert](04-expert/README.md): run lazy pipelines, async Tasks, effect
   handlers, and other programs, call C functions, or read design previews for
   ownership and macros.

The modules that come with the compiler, for files, paths, processes,
shared memory, the network, and math, are listed under
[Standard library](02-intermediate/05-modules.md#standard-library).

## Runnable Programs

The complete program corpus is [`docs/examples/`](../examples/README.md).
Examples are grouped by the same progression as this guide. Passing examples
are compiled and executed in the native test suite. Incomplete examples remain
strict xfails at their known parser, semantic, or code-generation stage.

## Related Material

- [Example index](../examples/README.md)
- [Language proposals](../proposals/README.md)
- [Normative grammar](../../src/parser/sigil.ebnf)

The compiler is a work in progress. Syntax and semantics can change between
releases.
