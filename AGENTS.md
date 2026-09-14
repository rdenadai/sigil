# AGENTS.md

Conventions and tooling reference for agents working on the Sigil compiler.
Read top-to-bottom on first session; rerun the TL;DR block before claiming
any change is done.

## TL;DR

```sh
uv run ruff format --check ./src && \
uv run ruff check ./src ./tests && \
uv run mypy src && \
uv run pytest tests -q
```

Stop on first failure. While iterating, rerun only the failing tool. Skip
`mypy` on a refactor-only diff that does not touch `src/`.

## Layout

```
src/
  lexer/         tokens, scanners, rules
  parser/        AST schema, Parser, sigil.ebnf (normative grammar)
  analyzer/      semantic analysis, types, symbols, errors
  codegen/       LLVM IR generation (llvmlite); C helpers in src/runtime/
  main.py        CLI: sigilc
  diagnostics.py structured JSON envelope (schema sigilc.diagnostics/1)
tests/
  lexer/  parser/  analyzer/  codegen/  cli/  e2e/  performance/
  test_examples.py  parse-every-example gate; 15-25 are xfail strict
docs/
  lang/        language reference, numeric reading order
  examples/    runnable .sl samples; numbering mirrors docs/lang/
conftest.py    shared fixtures: lex, parse, find_first, find_all
pyproject.toml requires-python >=3.13; deps: llvmlite
               dev: ruff, mypy, pytest, pytest-cov
.forgejo/workflows/python-tests.yml  CI: ruff format-check + lint + pytest
```

CLI: `uv run python src/main.py <file.sl>` with `--run --optimize --check
--format=json --verbose --build-dir`. The VS Code extension calls
`--check --format=json` on every keystroke; that path must not touch the
filesystem.

## Everytime rules

1. Run the TL;DR verify block before claiming success.
2. Surgical edits only. Do not refactor or "improve" code outside the
   touched area. Match existing style.
3. No new third-party dependencies without justification. Stack stays
   `llvmlite` + stdlib + dev tools (ruff, mypy, pytest).
4. Ruff is canonical. `line-length = 120`; `ruff format` is enforced in CI.
5. Never hand-edit `build/*` artifacts. Recompile from source.
6. Parser changes: consult `src/parser/sigil.ebnf` first. Update it if the
   grammar shifts; the reference is normative.
7. Codegen / runtime changes: keep `src/runtime/` C helpers
   self-contained; the linker pulls them in (`ownership.c`, `lists.c`,
   `maps.c`).
8. Do not promote `docs/examples/15-25` out of xfail without parser
   support to back it. The reservation table lives in
   `tests/test_examples.py::RESERVED_FEATURES`.
9. File size and folder structure:
   - Hard ceiling: **800 lines per file**. Exceeding it is a code smell,
     not a style preference.
   - **1-2 sibling files in one folder is fine.** A **3rd sibling in the
     same folder that all touch the same sub-domain = new subpackage.**
     Folder layout must mirror domain boundaries, not file count.
   - Subpackage shape: `src/<pkg>/<domain>/__init__.py` with public
     re-exports. Preserve the public API:
     ```python
     from src.parser import Parser, ASTNode, ASTType, ParserError
     ```
   - Mirror `tests/` only when the new subpackage has meaningful test
     surface. Tiny subpackages can share the parent test file.
   - Land splits as their own standalone `refactor(...)` commit. **Never
     bundle a split into a feature, fix, or doc PR.**
10. One logical change per commit. Subject is for humans, body explains
    *why* (the diff shows *what*).

## Commits (semantic / Conventional Commits)

Format: `<type>(<scope>): <subject>`

Types: `feat | fix | docs | style | refactor | test | perf | chore | build | ci`

Scopes (use the compiler stage when applicable):
`lexer | parser | analyzer | codegen | runtime | cli | examples | docs`

Rules:
- Subject: imperative mood, lowercase, no trailing period, <= 72 chars.
- Body: explain *why*, not *what*. Wrap at 72.
- Footer: `Refs: #NNN` for issues, `BREAKING CHANGE: <note>` when applicable.
- Repo history already follows this (`feat(classes):`, `fix:`,
  `docs:`, `style:`, `refactor:`, `test:`). Keep it consistent.
- One logical change per commit. No "while I was here" tidy-ups.

## Known state (do not fix opportunistically)

Three pre-existing mypy errors in `src/` that are out of scope for any
unrelated PR. Address in a dedicated PR; do not silently expand scope:

- `src/codegen/codegen.py:10` -- `ClassCodegenMixin._constructor_owner_index`
  override incompatible with base class.
- `src/lexer/scanners.py:259`  -- `int | None` operand in subtraction.
- `src/parser/base.py:203`     -- `ParserBase` missing `_statement` attribute.

## Build / run quick refs

```sh
# Compile to native executable (artifacts under build/)
uv run python src/main.py docs/examples/01-basics/02-variables.sl

# Compile and execute
uv run python src/main.py <file.sl> --run

# Optimize at -O3 (experimental; emits *_opt.ll)
uv run python src/main.py <file.sl> --optimize --run

# Stop after semantic analysis; no build/, no LLVM tooling.
# Used by the VS Code extension on every keystroke.
uv run python src/main.py <file.sl> --check

# JSON diagnostics envelope on stdout (requires --check)
uv run python src/main.py <file.sl> --check --format=json
```

## Testing quick refs

```sh
uv run pytest tests -q                            # all
uv run pytest tests/lexer -q                      # one stage
uv run pytest tests/parser/test_assignment.py -q  # one file
uv run pytest tests -q -m "not e2e and not performance"  # fast loop
uv run pytest tests/test_examples.py -q           # examples parse gate
uv run pytest tests --cov=src                     # coverage
```

The example parse gate (`tests/test_examples.py`) is the canonical
"did parser or grammar regress?" smoke test. Run it after any change to
`src/lexer/`, `src/parser/`, or `sigil.ebnf`.
