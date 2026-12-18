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

Use the [`bin/sigilc`](bin/sigilc) wrapper, or `uv run python -m src.main`
directly. The wrapper runs from the checkout root; direct invocation resolves
relative source paths from the current directory. Build artifacts default to
`build/` next to the source file. A relative `--build-dir` also resolves from
the source file's directory. On POSIX, native builds reuse C runtime objects
in `.sigil-runtime/` inside the build directory.

See the [example index](docs/examples/README.md) for runnable examples and
examples that demonstrate reserved syntax.

**Compile:**

```sh
bin/sigilc docs/examples/01-basics/02-variables.sl
```

Add `--verbose` when compiling to print tokens, AST, semantic analysis, and
LLVM IR to stdout.

**Compile and run:**

```sh
bin/sigilc docs/examples/01-basics/02-variables.sl --run
```

**Compile with optimizations:**

The experimental `--optimize` flag runs LLVM optimizations at `-O3` and saves
textual LLVM IR as `<name>_opt.ll` in the build directory. `--optm` is kept as
a temporary alias.

```sh
bin/sigilc docs/examples/01-basics/02-variables.sl --optimize --run
```

**Stop after semantic analysis (no codegen, no build artifacts):**

```sh
bin/sigilc <file.sl> --check
```

It exits 1 when it reports an error, so scripts and CI can use it as a gate.

**JSON diagnostics on stdout (used by the VS Code extension on every
keystroke):**

```sh
bin/sigilc <file.sl> --check --format=json
```
