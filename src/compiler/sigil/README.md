# The compiler written in Sigil

A source file goes through these stages:

```text
source.sl -> lexer -> parser -> analyzer -> codegen -> object file -> linked program
```

The `driver` runs the commands and calls each stage.

## How the folders map to modules

A `.sl` file is a module. A folder that directly holds numbered fragments (`01-*.sl.inc`, `02-*.sl.inc`) is also one
module, named after the folder: the build joins the fragments in the order of their file names. Any other folder only
groups modules by topic, so moving a file between groups does not change an import.

## Stages

| Folder | What it does |
|---|---|
| [`lexer/`](lexer/) | turns the text into tokens, and indentation into blocks; holds the tables of keywords and operators |
| [`parser/`](parser/) | builds the syntax tree: declarations and statements in `parser_core/`, expressions, types and patterns in `parser_expressions/` |
| [`analyzer/`](analyzer/) | resolves names and checks types, ownership and purity |
| [`codegen/`](codegen/) | writes LLVM IR and emits the objects |
| [`driver/`](driver/) | the command line: reads the project, runs the stages and the linker |

## `analyzer/`

| Path | What it does |
|---|---|
| `analyzer_core/` | the main pass over expressions, statements and declarations, in one subfolder for each topic: calls, classes, collections, comptime, contracts, declarations, effects, intrinsics, modules, patterns and types |
| `analyzer_records/` | layouts of records and variants, protocol conformance, row types and the names a module exports |
| `analyzer_ownership/` | who owns each value, and what happens to it on each way out |
| `builtins/` | types of the builtin operations on collections, iterators, matrices, text and math |
| `comptime/` | runs code and math at compile time |
| `flow/` | control flow, effects, blocking calls, patterns and pipes |
| `purity/` | what a pure function may do |
| `types/` | symbols, classes, scalar types and literal arithmetic |
| `analyzer_ffi.sl`, `analyzer_graph.sl` | the rules of C FFI, and the analysis across the modules of a program |

## `codegen/`

| Path | What it does |
|---|---|
| `codegen_scalars/` | the main lowering of expressions, statements and functions, in one subfolder for each topic: builtins, callables, classes, collections, contracts, effects, matrix, protocols and unions |
| `values/` | layouts of types and how values are built, read and released |
| `llvm/` | the calls to the LLVM library, linked libraries, C headers and the object cache |
| `testing/` | the entry point of a test program and the code of property cases |
| `codegen_driver.sl` | runs the lowering of a program and writes its files |

## `driver/`

| Path | What it does |
|---|---|
| `frontend.sl` | the entry point of the compiler |
| `commands/` | the command line: help, usage errors, `check`, `--version` and the flags of `sigilc` |
| `project/` | `sigil.toml`, the lock file, registries and paths |
| `packages/` | `sigil add`, `fetch`, `publish` and the git sources of dependencies |
| `source/` | loads the files of a program and leaves out the unused parts of the standard library |
| `injection/` | dependency injection and managed resources ([SEP-123](../../../docs/proposals/123-dependency-injection-and-managed-resources.md)) |
| `native/` | builds, links and runs programs and tests; `target_platform.sl` has what differs between platforms |
| `testing/` | property tests and test reports |
| `verification/` | `--verify`: turns contracts into questions for z3 |
| `formatter/` | `sigil fmt` |
| `linter/` | `sigil lint` |
| `compiler_diagnostics.sl`, `compiler_dump.sl` | diagnostics as JSON, and the dump of tokens and syntax trees |

The builds without LLVM use a stub for some modules: `codegen_driver.sl.inc` and `native_build.sl.inc` in `native/`,
and `package_git_tree.sl.inc` and `package_git_fetch.sl.inc` in `packages/`.

See the [bootstrap guide](../bootstrap/README.md) to build the compiler.
