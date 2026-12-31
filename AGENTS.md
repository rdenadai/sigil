# AGENTS.md

Conventions and tooling reference for agents working on the Sigil compiler.
Read top-to-bottom on first use. Choose checks from the final PR diff.

## TL;DR

Run `git diff --check "$(git merge-base origin/main HEAD)"` and inspect
untracked files. Substitute the actual PR target for `origin/main` throughout.

### Documentation only

For Markdown-only changes, skip Ruff, mypy and the general pytest suite,
including the native and performance suites. Check the edited text and links.

- For the root `README.md` or Markdown under `docs/`, run
  `bash .forgejo/ci/check-docs.sh origin/main`.
  It checks guide links and status, adds catalog validation for SEPs and
  selects the diagnostic table or native async example test when its
  source page changes. Regenerate a stale SEP index as described below.
- For other Markdown, including `AGENTS.md`, check affected commands or
  references directly. No compiler run is required.

### Workflow changes only

For workflow definitions, documentation checks and their instructions,
validate YAML, path filters and affected commands. Run
`bash .forgejo/ci/check-docs.sh` to verify the documentation workflow
itself. Compiler and test infrastructure changes still follow the code rules.

### Code and mixed changes

Use the normal checks below for code, tests, build inputs and executable
examples, including `.sl`, manifests and lockfiles under `docs/examples/`.
For mixed changes also run the applicable documentation checks.

```sh
uv run ruff format --check ./src && \
uv run ruff check ./src ./tests && \
uv run pytest tests -q -m "not e2e and not performance" && \
uv run python .forgejo/ci/check-mypy.py
```

Notes on the block:

- During iteration, run Ruff on touched files and focused tests for the
  affected behavior. For ownership, `resume`, or abort changes, include
  relevant ASan tests.
- Run this block when finishing a batch of changes. It excludes `e2e` and
  `performance`; run relevant native or performance tests separately.
- Run the full suite (`uv run pytest tests -q`) once on the final code diff
  before opening a PR, including `e2e` and `performance`. Repeat only when
  investigating failures or after further code changes.
- Run performance tests when changes may affect compilation cost or LLVM IR
  size.
- The mypy gate permits existing diagnostics from the reviewed baseline.
  See [Python CI](.forgejo/ci/README.md) for updating the baseline.
- Stop on first failure. While iterating, rerun only the failing tool.

## Versions and roadmap

Decided on 2026-12-30.

- Once the migration in PR #657 is merged, the compiler written in Sigil becomes
  the default compiler of the language, in a PR of its own. The Python compiler
  then stays only as history. Until that PR lands, the Python compiler is the
  default and the reference.
- Versions are `vMAJOR.MINOR.PATCH`. The first published one is `v0.1.0`, the
  first build of the compiler written in Sigil. It also seeds later builds.
  Publish it only after the switch of the default.
- Before `v1.0.0`, raise `MINOR` for a new feature or an incompatible change and
  `PATCH` for a fix.
- `v1.0.0` follows these stages, in this order:
  1. Implement SEP-123 (dependency injection and managed resources), then
     SEP-122 (unified test API), which depends on it.
  2. Implement SEP-119 (union type syntax) and SEP-120 (closed error sets), so
     that new tests use the final syntax.
  3. Port the tests that are still in Python to Sigil with the SEP-122 API.
     Group programs by topic, keep one file for each syntax error, and expect
     the exact list of diagnostics.
  4. Implement SEP-094 (native dependencies), which SEP-111 to SEP-115 need,
     then the other `accepted` SEPs.
  5. A larger stage of fine tuning.

## Layout

```
src/
  compiler/sigil/   the default compiler, written in Sigil
  compiler/bootstrap/ build, bundle, install and release scripts
  lexer/         tokens, scanners, rules
  parser/        AST schema, Parser, sigil.ebnf (normative grammar)
  analyzer/      semantic analysis, types, symbols, errors
  codegen/       LLVM IR generation (llvmlite); C helpers in src/runtime/
  main.py        Python reference CLI: sigilc
  diagnostics.py structured JSON envelope (schema sigilc.diagnostics/1)
packages/        official packages in Sigil, each with its own `*_test.sl`
tests/
  lexer/  parser/  analyzer/  codegen/  cli/  e2e/  performance/
  benchmarks/       standalone programs and runners for comparing builds
  properties/       tests of the language in Sigil, run by e2e/properties
  test_examples.py  example pipeline gate; known gaps are strict xfails
docs/
  lang/        user-facing language guide; current and proposed language behavior
  proposals/   every SEP, including implemented and incomplete designs
  examples/    compiler corpus; runnable .sl samples and strict xfails
  development/ notes for maintainers, such as the test of each memory guarantee
  proposals/README.md global index of all SEPs
conftest.py    shared fixtures: lex, parse, find_first, find_all
pyproject.toml requires-python >=3.13; deps: llvmlite
               dev: ruff, mypy, pytest, pytest-cov, pytest-xdist
.forgejo/workflows/python-tests.yml  CI: ruff, mypy, fast pytest, native compiler build,
                                     native tests in parallel (e2e nightly), performance
```

The lexer, parser, analyzer, codegen and `main.py` entries above are the Python
reference: stage zero of the bootstrap, kept for comparison. The test suite
exercises it.

CLI: `bin/sigilc <file.sl>` with `--run --optimize --check
--format=json --verbose --build-dir`. The VS Code extension calls
`--check --format=json` on every keystroke; that path must not touch the
filesystem.

## Everytime rules

1. Run the applicable TL;DR checks before claiming success.
2. Surgical edits only. Do not refactor or "improve" code outside the
   touched area. Match existing style.
3. No new third-party dependencies without justification. Stack stays
   `llvmlite` + stdlib + dev tools (ruff, mypy, pytest and its plugins).
4. Ruff is canonical. `line-length = 120`; `ruff format` is enforced in CI.
5. Never hand-edit `build/*` artifacts. Recompile from source.
6. Parser changes: consult `src/parser/sigil.ebnf` first. Update it if the
   grammar shifts; the reference is normative.
7. Codegen / runtime changes: keep `src/runtime/` C helpers
   self-contained; the linker pulls them in (`ownership.c`, `lists.c`,
   `maps.c`).
8. Promote reserved examples out of xfail only when their syntax parses.
   The reservation table lives in `tests/test_examples.py::RESERVED_FEATURES`.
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
11. Every change lives in a worktree. New features, fixes, refactors, and
    docs changes branch off `main` (or the active release branch) in
    their own worktree. Use the helper:

    ```sh
    bash ~/.config/opencode/skills/ce-worktree/scripts/worktree-manager.sh \
        create <branch-name> main
    ```

    - Branch name follows the conventional commit scope:
      `feat/<area>-<thing>`, `fix/<area>-<thing>`, `chore/<thing>`.
    - One worktree per concern. Never mix uncommitted WIP on a branch that
      already has an open PR.
    - Push and PR from the worktree. After merge, remove with
      `git worktree remove .worktrees/<branch>`.

## Pull requests (Forgejo)

Push the worktree branch, then create the PR through the Forgejo REST
API. The token must live in an environment variable; export it in a
separate step so the shell expands the value when curl runs. Never
inline a real token in shell history, scripts, or commits.

```sh
# 1. Push the worktree branch (preserves the upstream tracking ref).
git push -u origin HEAD

# 2. Export the token. Substitute a real token here; revoke after use.
export FORGEJO_TOKEN="<forgejo-access-token>"

# 3. Create the PR. Replace <owner>, <repo>, <branch>, <pr-title>,
#    and <pr-body> with real values. Read <pr-body> from a file with
#    jq --rawfile to avoid shell-quoting pitfalls:
#        --arg body "$(cat /tmp/pr-body.md)"
#    is unsafe when the body contains backticks or unescaped quotes.
curl -fsS -X POST \
    "https://git.rdenadai.dev/api/v1/repos/<owner>/<repo>/pulls" \
    -H "Authorization: token ${FORGEJO_TOKEN}" \
    -H "Content-Type: application/json" \
    --data "$(jq -n \
        --arg title "<pr-title>" \
        --arg head "<branch>" \
        --arg base "main" \
        --arg body "$(cat <pr-body-file>)" \
        '{title:$title, head:$head, base:$base, body:$body}')"
```

Trap: a one-liner such as `FORGEJO_TOKEN=... curl ... -H
"Authorization: token $FORGEJO_TOKEN"` expands to an empty
`Authorization` header because the shell resolves `$FORGEJO_TOKEN`
before the variable assignment is visible to curl. Always export the
variable first, then run curl in a separate command.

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

## Designing builtins and standard library APIs

Before adding a public operation, check existing builtins, methods and
stdlib functions, including pending SEPs. Prefer one source-first builtin
when several source types share an operation and the compiler can resolve
it from the argument types and arity. Keep direct and piped calls equivalent
under [SEP-029](docs/proposals/029-lazy-pipeline-operations.md). Avoid
parallel method and module aliases for the same behavior.

Keep domain-specific operations in their module or type. For a new builtin
or overload, explain why it belongs in the language and check for collisions
with existing identifiers and imports. Document accepted inputs, inferred
results, evaluation order, laziness, effects and errors for each form.
Include examples and tests for both spellings and for ambiguous or invalid
calls. Mark proposed extensions separately from implemented behavior.

## Language Documentation and SEPs

Every SEP lives in `docs/proposals/`, regardless of status. SEP IDs are global
and stable; they do not depend on the user-guide structure or reading order.
The global index is `docs/proposals/README.md`. The `docs/lang/` tree is user-facing
language documentation and may describe current and proposed behavior.

`docs/examples/` is the compiler example corpus, not a promise that every
feature is implemented. Keep `RESERVED_FEATURES`, `SEMANTIC_FAILURES`, and
`CODEGEN_FAILURES` in `tests/test_examples.py`; each incomplete example must
remain covered by a strict xfail for its expected error family at the failing
pipeline stage. Update or remove a failure classification when implementation
advances. Every runnable example needs an exit status or stdout expectation
in `tests/e2e/test_example_programs.py`.

`docs/lang/` is explanatory language documentation. It may describe implemented,
partial, reserved, and proposed features, but each page must label availability
and link to its authoritative proposal. Inline snippets are documentation and
are not executable test fixtures. Runnable compiler programs belong in
`docs/examples/`, where parser, semantic, codegen, and native execution status
is enforced by tests.

Feature tests and strict xfail reasons must reference the corresponding
`docs/examples/*.sl` coverage program, not the SEP that defines the contract.

Frontmatter schema (date fields are ISO `YYYY-MM-DD` or empty):

- `sep`: 3-digit ID matching the filename prefix; globally stable
- `status`: `proposed | accepted | in-progress | partial | implemented | reserved | deferred | rejected | superseded`
- `proposed`: when the proposal first landed
- `approved`: when the design was explicitly accepted
- `implemented`: when end-to-end pipeline coverage was reached
- `superseded-by`: ID of the replacement SEP, when applicable
- `categories`: nonempty inline list of topics from the SEP index
- `depends-on`: inline list of direct prerequisite IDs, without cycles
- `related`: inline list of related IDs without an ordering constraint

The page title is the H1; do not duplicate it in frontmatter.

Start from [TEMPLATE.md](docs/proposals/TEMPLATE.md). Follow the
[lifecycle](docs/proposals/README.md#lifecycle) for design approval,
implementation and delivery. Approval and a documentation merge are
separate decisions. After editing indexed metadata run `bin/sigilc tools/sep_index.sl`
and `tools/build/sep_index` at the repository root. Commit the refreshed
README with the proposal. Verify with `tools/build/sep_index --check` and
`uv run pytest tests/test_guide_status.py -q`.

### Dated updates to existing SEPs

Every edit to an existing numbered SEP, including metadata or status changes,
must append a dated update to that file in the same commit. Keep one
`## Revision history` section at the very end, after references. Use
`### Update — YYYY-MM-DD` with the actual edit date. Append a separate bullet
for each change under that day's heading, oldest first. Preserve earlier
entries. State what changed and why, identify any compatibility impact and
link the decision, issue or evidence when available.

Keep the body and frontmatter accurate. A history entry cannot substitute
for updating the current contract. Preserve original milestone dates unless
correcting a documented error. Initial submission uses `proposed` and needs
no update entry. The generated index and template are outside this rule.
Follow the [revision history convention](docs/proposals/README.md#recording-updates).

## Known state (do not fix opportunistically)

Raw mypy still reports existing typing issues in `src/`, especially across
mixin boundaries. Use `uv run mypy src/<pkg>/<file>.py` for local diagnosis
and the baseline gate for verification. Fix unrelated typing debt in
dedicated, scoped changes.

## Build / run quick refs

`bin/sigil` and `bin/sigilc` run the native compiler in `SIGIL_TOOLCHAIN` or
`build/installed`. Install the pinned release once per checkout:

```sh
bash src/compiler/bootstrap/fetch-release.sh
```

That release does not contain your changes to `src/compiler/sigil`. Build them
with [`rebuild.sh`](src/compiler/bootstrap/README.md) and set
`SIGIL_TOOLCHAIN` to the new directory.

```sh
# Compile to native executable (artifacts in build/ next to the source)
bin/sigilc docs/examples/01-basics/02-variables.sl

# Compile and execute
bin/sigilc <file.sl> --run

# Compile and print tokens, AST, semantic analysis, and LLVM IR
bin/sigilc <file.sl> --verbose

# Optimize at -O3 (experimental; emits *_opt.ll)
bin/sigilc <file.sl> --optimize --run

# Stop after semantic analysis; no build/, no LLVM tooling.
# Used by the VS Code extension on every keystroke.
bin/sigilc <file.sl> --check

# JSON diagnostics envelope on stdout (requires --check)
bin/sigilc <file.sl> --check --format=json
```

To run the Python reference, use `uv run python -m src.main <file.sl>` with the
same flags. Run it as a module, not as a script, so `import src` resolves.

See `docs/examples/README.md` for example status. `--check` reports parser
and semantic errors without compiling; it does not cover codegen or execution.

## Testing quick refs

```sh
uv run pytest tests -q                                       # all
uv run pytest tests/lexer -q                                 # one stage
uv run pytest tests/analyzer/test_assignment.py -q           # one file
uv run pytest tests -q -m "not e2e and not performance"      # fast loop
uv run pytest tests -q -m "e2e and not performance" -n auto  # native tests, in parallel
uv run pytest tests -q -m performance                        # alone: they have time limits
uv run pytest tests/test_examples.py -q                      # examples parse gate
uv run pytest tests --cov=src                                # full + coverage
```

Every test under `tests/e2e` gets the `e2e` marker from `conftest.py`. Compile
programs there with `run_program`, `compile_program` or `run_with_asan` from
`tests/e2e/native_harness.py`: they share one loaded compiler, forked for each
program, and one prebuilt copy of the C runtime. Both otherwise take most of
each test. `test_example_programs.py` keeps the shipped `python -m src.main`
path covered.

CI runs these tests against the native compiler, not the Python one, so they
must pass with `SIGIL_STANDALONE_E2E` set. See
[Python CI](.forgejo/ci/README.md) for the commands.

`run_with_asan` runs the program a second time, with AddressSanitizer for the
program and the C runtime, and UndefinedBehaviorSanitizer for the C runtime.
Repair what they report. A suppression needs the reason next to it.

Set `SIGIL_ASAN_CACHE=<folder>` to keep the AddressSanitizer builds between
local runs. A program whose IR, runtime and tools did not change skips the
build, never the run. CI builds all of them. The folder only grows: delete it
when it is too large. Do not set `PYTHONDONTWRITEBYTECODE`: every compiler
process then compiles its Python sources again.

The example parse gate (`tests/test_examples.py`) is the canonical
"did parser or grammar regress?" smoke test. Run it after any change to
`src/lexer/`, `src/parser/`, or `sigil.ebnf`.

## Runtime errors

When a program performs an invalid operation that cannot return a `Result` or
`Option`, report the error on standard error and terminate with a nonzero exit
status. Identify the operation and explain the failure. For an invalid index,
include both the index and the collection length. Keep internal invariant traps
separate from user-facing errors. Cover the message, exit status, and normal
behavior with native tests.

An index out of range ends with `exit(1)`, which writes the text in the buffers of
open files. A broken contract or a failed `assert` aborts and drops that text.

Generated code stops through `_trap_if` or `_trap_target` (`src/codegen/traps.py`),
which print the message and the position and share one cold block per function
and reason. The runtime uses `sigil_report` or `sigil_report_at`, then
`sigil_stop`. A stack overflow is a signal: `src/runtime/stack.c` explains it.
A bare `llvm.trap` or `abort` is only for a state that no program reaches.
