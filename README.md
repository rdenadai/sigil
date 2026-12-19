# Sigil

<p align="center">
    <img src="https://git.rdenadai.dev/rdenadai/sigil/raw/branch/main/static/flogo.png" alt="Sigil programming language logo" width="200"/>
</p>

<p align="center">
    <em>A modern programming language.</em>
</p>

---

> [!WARNING]
> Sigil is a work in progress and is not yet stable. It is under active development, and breaking changes are expected.

## Language Documentation

The user-facing reference is organized by feature complexity in
the [language guide](docs/lang/README.md). To see how the features fit
together, [build a temperature monitor](docs/lang/temperature-monitor.md)
in three runnable stages. More standalone examples live in
[`docs/examples/`](docs/examples/README.md); future, partial, reserved, and
rejected features live in [`docs/proposals/`](docs/proposals/README.md),
indexed in the [proposal index](docs/proposals/README.md#sep-index).

## Requirements

To build and run Sigil, you need the following dependencies installed on your system:

- **Python 3.13+**: Can be installed using [pyenv](https://github.com/pyenv/pyenv) or [asdf](https://github.com/asdf-vm/asdf).
- **[uv](https://docs.astral.sh/uv/)**: A fast Python package installer from Astral.
- **[LLVM](https://releases.llvm.org/)**: The compiler infrastructure.
- **C compiler**: `cc` on Linux/BSD, `clang` on macOS, or `cl.exe` on Windows.

## Architecture

The Sigil compiler is built with a modular architecture, following a classic multi-stage compilation pipeline. The entire frontend is written in Python.

```
+------------------------------------------+
|      Frontend (Python)                   |
+------------------------------------------+
|                                          |
|      Source Code (.sl)                   |
|           |                              |
|           v                              |
|         Lexer --(Tokens)-->              |
|           |                              |
|           v                              |
|         Parser --(AST)-->                |
|           |                              |
|           v                              |
|   Semantic Analyzer --(Validated AST)--> |
|           |                              |
|           v                              |
|     Code Generator                       |
|           | (LLVM IR)                    |
|           v                              |
+------------------------------------------+
              |
              v
+------------------------------------------+
|    Backend (LLVM Toolchain)              |
+------------------------------------------+
|                                          |
|       LLVM IR (.ll)                      |
|           |                              |
|     +-----+------+                       |
|     |            |                       |
|     v            v                       |
| opt (Optional)   llc                     |
|     |            ^                       |
| (Optimized IR)   |                       |
|     |            |                       |
|     +------>-----+                       |
|                  | (Object File .o)      |
|                  v                       |
|                 gcc                      |
|                  | (Executable)          |
|                  v                       |
|             Executable                   |
|                                          |
+------------------------------------------+
```

1.  **Lexical Analysis (`Lexer`)**: The source code is first processed by the lexer, which scans the text and converts it into a stream of tokens. This stage handles indentation, comments, and the basic elements of the language like keywords, identifiers, and operators.

2.  **Syntactic Analysis (`Parser`)**: The parser takes the stream of tokens and constructs an Abstract Syntax Tree (AST). This tree represents the hierarchical structure of the code and validates it against the language's grammar.

3.  **Semantic Analysis (`Analyzer`)**: The semantic analyzer traverses the AST to check for semantic correctness. It builds a symbol table to track variables, functions, and types, ensuring that the code is logically sound (e.g., type checking, scope resolution).

4.  **Code Generation (`CodeGenerator`)**: After analysis, the code generator walks the AST and translates it into LLVM Intermediate Representation (IR).

5.  **Backend Compilation**: The generated LLVM IR is then passed to the LLVM toolchain:
    - **`opt`**: An optional step to optimize the LLVM IR.
    - **`llc`**: Compiles the IR into a native object file (`.o`).
    - **C compiler**: Links the object file to produce a final executable.

## How to Run

`uv sync` installs two commands in the project environment:

- `sigil` runs, builds, checks, and tests programs.
- `sigilc` is the original compiler entry point. Its flags stay stable because
  the VS Code extension calls it.

Run them with `uv run sigil ...`, or use the [`bin/sigil`](bin/sigil) and
[`bin/sigilc`](bin/sigilc) wrappers from any folder. The wrappers keep your
working directory, so relative paths work. `uv run python -m src.main` and
`uv run python -m src.cli` also work from the checkout root.

Build artifacts default to `build/` next to the source file. A relative
`--build-dir` also resolves from the source file's directory. On POSIX, native
builds reuse C runtime objects in `.sigil-runtime/` inside the build directory.

See the [example index](docs/examples/README.md) for runnable examples and
examples that demonstrate reserved syntax.

**Compile and run:**

```sh
bin/sigil run docs/examples/01-basics/02-variables.sl
bin/sigil docs/examples/01-basics/02-variables.sl     # same thing
```

Compiler options go before the file. Every argument after the file goes to the
program; a single `--` right after the file is dropped. `sigil run` exits with the
program's status, or 128 + N when signal N kills it, as a shell does. A file that starts with
`#!/usr/bin/env sigil` runs as a script when `sigil` is on your `PATH`.

**Compile only:**

```sh
bin/sigil build docs/examples/01-basics/02-variables.sl
```

Add `--verbose` to print tokens, AST, semantic analysis, and LLVM IR to stdout.
The experimental `--optimize` flag runs LLVM optimizations at `-O3` and saves
textual LLVM IR as `<name>_opt.ll` in the build directory.

**Stop after semantic analysis (no codegen, no build artifacts):**

```sh
bin/sigil check <file.sl>
bin/sigil check --format=json <file.sl>
```

It exits 1 when it reports an error, so scripts and CI can use it as a gate.
With `--format=json` it prints a diagnostic envelope on stdout and exits 0.

**Run tests:**

```sh
bin/sigil test <file-or-folder>
```

See [Testing](docs/lang/02-intermediate/09-testing.md).

**Format source files:**

```sh
bin/sigil fmt [file-or-folder...]
bin/sigil fmt --check <file-or-folder>
bin/sigil fmt --diff <file-or-folder>
bin/sigil fmt --stdin < file.sl
```

`--check` and `--diff` write nothing and exit 1 when a file would change. See
[Formatting Source Code](docs/lang/formatting.md).

**Lint source files:**

```sh
bin/sigil lint [file-or-folder...]
bin/sigil lint --fix <file-or-folder>
bin/sigil lint --format=json <file.sl>
```

Warnings exit 0; a rule set to `deny` in the `[lint]` table of `sigil.toml`
exits 1. See [Linting Source Code](docs/lang/linting.md).

**Link C libraries:**

```sh
bin/sigil build --link-lib=m --link-search=/opt/lib --link-arg=-Wl,--as-needed <file.sl>
```

The three flags repeat and apply only at the link step. Write `--link-arg=...`
with `=` when the value starts with `-`. With cl.exe on Windows, libraries are
passed as `name.lib` and folders as `/LIBPATH:`.

**Export to C:** `--emit=header` and `--emit=staticlib` write a header and a
static library for the `extern 'C'` exports of a file. `--emit` repeats; the
default is `exe`. See [C foreign functions](docs/lang/04-expert/09-c-ffi.md).

**Projects:** a folder with a `sigil.toml` file is a project:

```toml
[package]
name = "demo"
version = "0.1.0"
```

The compiler finds the nearest `sigil.toml` above the file it builds and
resolves local imports from that folder, so `tests/util_test.sl` imports
`lib.util` like `app/main.sl` does. Without `sigil.toml`, imports resolve from
the folder of the file being compiled.

`[dependencies]` in `sigil.toml` lists path and git packages. `sigil add`,
`remove`, `fetch`, `update`, and `tree` manage them, and `sigil.lock` records
the resolved versions. See [Packages](docs/lang/02-intermediate/10-packages.md).

**`sigilc` equivalents:**

```sh
bin/sigilc <file.sl>                       # sigil build
bin/sigilc <file.sl> --run                 # sigil run (stops the program after 10 s)
bin/sigilc <file.sl> --check --format=json # sigil check --format=json
bin/sigilc --test <file-or-folder>         # sigil test
```

`sigilc` also accepts the link flags.
