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
for the lexer, parser, analyzer and driver. The bootstrap joins each module's
numbered `.sl.inc` fragments in order in a temporary build workspace.

The test suite for the native CLI disables the Python lexer, parser, semantic
analyzer, and graph analyzer. It covers module imports, JSON diagnostics, and
program and test execution through LLVM. The remaining semantic parity work is tracked in
[Forgejo #466](https://git.rdenadai.dev/rdenadai/sigil/issues/466).

## Self-hosted compiler target

The lexer, parser, analyzer and code generator will compile together into one
Sigil executable. The analyzer will pass the annotated AST to the code generator
in the same process. The code generator will use the LLVM C API to verify and
optimize the module and emit a target object. The existing runtime and system
linker participate in turning that object into a program.

The Python compiler builds the initial Sigil executable during the transition.
Once the native compiler supports its own sources, the bootstrap will build a
second compiler with the first, then compare diagnostics, emitted programs and
the results of a self-build. The distributed compiler will run without Python.

### Experimental native object emission

Build the driver against the LLVM shared library for x86-64. Give its
`emit-object` command a destination path and pass the Sigil source on standard input.

```sh
uv run python -m src.frontend.build --llvm-library /path/to/libLLVM.so build/sigil-native
build/sigil-native emit-object build/example.o < example.sl
```

The first codegen pass covers `int32` functions, local variables, calls, control
flow and checked addition, subtraction and multiplication. It emits an object
that uses the existing Sigil C runtime. The same driver also offers the
experimental frontend commands described above.

For performance comparisons, run the Python reference and the native driver on
the same inputs, target and LLVM optimization settings. Record compile time
through object emission, link time, the generated program's execution time, and
peak RSS for each stage. Run the Python suite during the port to preserve
behavior and provide a shared benchmark workload. Port language tests to Sigil
after parity so the new compiler can run its own suite.
