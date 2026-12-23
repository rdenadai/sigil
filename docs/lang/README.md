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

## Start Here

[Getting started](getting-started.md) installs Sigil, runs a program, and makes a
small project with a test. It also has a table for Python programmers.

`sigil fmt` rewrites files in the one canonical style; see
[Formatting Source Code](formatting.md). `sigil lint` reports unused names and
dead code; see [Linting Source Code](linting.md). When the compiler rejects a
program, it prints a code such as `E0300`; see
[Reading Compiler Errors](errors.md).

The [feature index](features.md) lists every feature with its page, SEP, example,
and status.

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

The modules that come with the compiler, for files, paths, processes, the
network, and math, are listed under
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
