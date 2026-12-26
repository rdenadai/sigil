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

The Sigil sources live under `src/frontend/sigil`. The bootstrap joins the
numbered `.sl.inc` fragments of a compiler module in order. Each fragment groups the methods for one part of that module. The
assembled files and build artifacts live in a temporary workspace.

The test suite for the native CLI disables the Python lexer, parser, semantic
analyzer, and graph analyzer. It covers module imports, JSON diagnostics, and
program and test execution through LLVM. The remaining semantic parity work is tracked in
[Forgejo #466](https://git.rdenadai.dev/rdenadai/sigil/issues/466).
