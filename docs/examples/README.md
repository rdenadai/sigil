# Examples

One program for each feature, in the order of the [language guide](../lang/README.md).
The [feature index](../lang/features.md) leads from a feature to its program, and
the [temperature monitor tutorial](../lang/temperature-monitor.md) builds one
project from three of them.

Run a program with `sigil run`:

```sh
sigil run docs/examples/01-basics/02-variables.sl
```

A `passing` program compiles, runs, and gives the result that the tests expect. An
`xfail reserved` program shows the syntax of a [planned
feature](../lang/04-expert/planned.md), which the compiler refuses.
A program with syntax that only the compiler written in Sigil reads has a status that says so.

The numbers in the file names order the programs. They are not SEP numbers.

## Index

Each folder has its own list, with the feature and status of every program.

| Folder | What is in it | Programs |
|---|---|---|
| [Basics](01-basics/README.md) | The core of the language: names, values, text, control flow and functions | 19 |
| [Intermediate](02-intermediate/README.md) | What a real program needs: collections, classes, modules, tests and the standard library | 74 |
| [Advanced](03-advanced/README.md) | The type system: how to describe data and what a function accepts | 28 |
| [Expert](04-expert/README.md) | Effects, concurrency, pipelines, C interfaces and proofs | 46 |

The HTTP request in [Async and Await](../lang/04-expert/02-async.md) is not a program
here, because it needs a network. It is tested against a local server.

## Tests

```sh
uv run pytest tests/test_examples.py -q
uv run pytest tests/e2e/test_example_programs.py -q
```

The first compiles every program to LLVM IR, and the second runs the passing ones
and compares their output. The `Status` column of each list mirrors the `RESERVED_FEATURES`,
`SEMANTIC_FAILURES`, and `CODEGEN_FAILURES` tables in `tests/test_examples.py`. An
`xfail` program must fail with the expected error at the listed stage.
