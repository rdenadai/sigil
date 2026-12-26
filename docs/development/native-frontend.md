# Native frontend bootstrap

Build the Sigil lexer, parser, and analyzer with the existing compiler and LLVM.
The build produces one executable.

```sh
uv run python -m src.frontend.build build/sigil-frontend
export SIGIL_NATIVE_FRONTEND="$PWD/build/sigil-frontend"
uv run sigil check docs/examples/01-basics/02-variables.sl
uv run pytest tests/frontend -q
```

The environment variable selects the experimental frontend for `sigil check`,
`sigil build`, `sigil run`, `sigil fmt`, and `sigil test` with the built-in property generators. The CLI sends source snapshots to the executable
and uses its AST, diagnostics, and semantic metadata. The compiler uses the
existing LLVM backend to emit programs. The bootstrap itself uses the Python
compiler so it can start from a checkout without a native executable.

The Sigil compiler sources live under `src/compiler/sigil`, with separate directories
for the lexer, parser, analyzer, code generator and driver. The bootstrap joins each module's
numbered `.sl.inc` fragments in order in a temporary build workspace.

The test suite for the native CLI disables the Python lexer, parser, semantic
analyzer, and graph analyzer. It covers module imports, JSON diagnostics, and
program and test execution through LLVM. The remaining semantic parity work is tracked in
[Forgejo #466](https://git.rdenadai.dev/rdenadai/sigil/issues/466).

## Final goal for the self-hosted compiler

The lexer, parser, analyzer and code generator are written entirely in Sigil and
live in separate directories under `src/compiler/sigil`. They compile together
into one executable. The normal compile path passes the source, syntax tree and
semantic metadata between stages in memory. The code generator calls the LLVM C
API in the same process to verify and optimize each module and emit the target
object. The existing Sigil runtime and platform linker turn the objects into
programs.

The Python toolchain builds the first native compiler during the transition.
The first native compiler then builds a second compiler from the same source.
The distributed compiler uses the native pipeline by default and runs without
Python or llvmlite. The bootstrap remains versioned and reproducible.

### Completion criteria

- Match the reference compiler for tokens, ASTs, diagnostic messages and source
  positions, type checking, module and package resolution, CLI behavior, and
  the behavior of generated programs. Run successful and failing cases with
  the Python frontend and code generator disabled on the native path.
- Complete a self-build and compare the second compiler with the first on the
  same corpus and bootstrap sources. Record reproducible behavior and compiler
  equivalence before changing the default.
- Use the Python regression and differential suites to check parity throughout
  the migration. Run the full suite against both compilers once the native
  stages are connected. After parity, port language tests to Sigil and run them
  with the compiler produced by the self-build.
- Use the same suite workloads to compare the compilers. Under identical inputs,
  target, LLVM version and optimization settings, record wall time for each
  compiler phase through object emission, link time, generated-program runtime
  and peak RSS for the compiler and generated programs. Record results relative
  to the Python baseline and any regressions in Forgejo #466.

### Experimental native object emission

Build the driver against the LLVM shared library for x86-64. Give its
`emit-object` command a destination path and pass the Sigil source on standard input.

```sh
uv run python -m src.frontend.build --llvm-library /path/to/libLLVM.so build/sigil-native
build/sigil-native emit-object build/example.o < example.sl
build/sigil-native compile-object example.sl build/example.o
```

The experimental backend covers scalar functions, checked integer operations,
floating-point arithmetic, control flow, strings and string interpolation. It
also supports records with explicit field values, `Option` and `Result`
values, `??`, ternaries, and `try` with the same error type as the enclosing
function. Fixed-arity C imports and typed pointer operations use the C ABI.
Lists use the existing runtime for storage, element ownership and indexed
operations. List elements can hold other lists, and record fields take frozen
copies of lists. A `for` loop can use a list, a range expression, or a direct
call to `range`.
Both object commands resolve local `.sl` modules and standard modules, including
aliases and transitive imports. The bootstrap embeds the standard sources and
prelude in the executable, so a project's `std` directory cannot replace them.
Standard module code generation is available for the operations covered by the
native backend. Both commands emit an object that links with the existing Sigil C
runtime. Use `SIGIL_NATIVE_CODEGEN` to run the native codegen tests against the
resulting compiler executable. The same executable also offers the experimental
frontend commands described above.

For performance comparisons, run the Python reference and the native driver on
the same inputs, target and LLVM optimization settings. Record compile time
through object emission, link time, the generated program's execution time, and
peak RSS for each stage. Run the Python suite during the port to preserve
behavior and provide a shared benchmark workload. Port language tests to Sigil
after parity so the new compiler can run its own suite.
