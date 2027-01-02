# AGENTS.md

Rules for anyone, person or agent, who changes this repository.

## Principles

- Simple over complex, short over long, useful over pure. YAGNI, KISS, DRY.
- Touch only what the task needs. Do not refactor or reformat what is not broken.
  Match the existing style.
- No unrequested abstractions, options or scaffolding for later.
- Remove what your change orphans. Mention other dead code, do not delete it.
- Fix errors before moving on. Never skip a failure.
- If unsure, say so. Do not guess.
- In docs, comments and commits: no emoji, no em dashes, no smart quotes.

## Safety

- Never read secrets (`.env` files, credential stores, keys, tokens) and never
  print one in output, logs, errors or commits. Refer to them by name.
- Ask before deleting files, branches, tags or data, or overwriting what cannot
  be recovered.
- A new third-party dependency needs a reason. The Python side uses `llvmlite`,
  the standard library and the development tools only.

## The repository

The compiler of the language is written in Sigil. The Python compiler in `src/`
is the historical reference and stage zero of the bootstrap: it gets no new
features. New language work goes into `src/compiler/sigil`.

| Path | What it is |
|---|---|
| `src/compiler/sigil/` | the compiler; see its [README](src/compiler/sigil/README.md) |
| `src/compiler/bootstrap/` | build, bundle, install and release scripts |
| `src/runtime/`, `src/std/` | the C runtime and the standard library |
| `src/parser/sigil.ebnf` | the grammar, which is normative |
| other folders of `src/` | the Python compiler |
| `packages/` | official packages in Sigil, each with its `*_test.sl` |
| `tests/` | pytest suites, Sigil programs and benchmarks |
| `docs/lang/` | the user guide |
| `docs/proposals/` | every SEP; `README.md` is the generated index |
| `docs/examples/` | runnable programs and strict xfails |
| `.forgejo/` | CI; see [Python CI](.forgejo/ci/README.md) |

LLVM 21 is the only supported version. Releases are Linux x86-64.

## Working

- Work in a worktree on a branch from the open release branch, never in the main
  checkout:
  `git worktree add -b fix/area-thing .worktrees/fix/area-thing origin/release/vX.Y.Z`.
  Without an open release branch, and for a hotfix, use `origin/main`.
- One concern per branch and per PR.
- Never use a bare `git stash`: the stash is shared between worktrees.
- `bin/sigil` runs the compiler in `SIGIL_TOOLCHAIN` or `build/installed`, filled
  by `bash src/compiler/bootstrap/fetch-release.sh`. That release does not contain
  your changes: build them as the [bootstrap guide](src/compiler/bootstrap/README.md)
  and [Python CI](.forgejo/ci/README.md) describe.
- The Python reference runs as `uv run python -m src.main <file.sl>`.

## Code

- A code file has at most 800 lines. Split by domain, not by size, in a
  `refactor` PR of its own.
- A third file of one sub-domain in a folder asks for a subfolder. In Sigil, a
  folder that holds `NN-*.sl.inc` fragments is one module. In Python, a new
  subpackage keeps the public imports.
- Parser changes start from `src/parser/sigil.ebnf` and update it.
- A new C symbol of the runtime goes into `RUNTIME_C_SYMBOLS`
  (`src/analyzer/c_symbols.py`) and into the snapshot
  `src/compiler/bootstrap/analyzer_c_names.sl`.
- `sigil check` writes no files: editors run it on every keystroke.
- Never edit files in `build/`.

## Verification

**Relaxed until v1.0.0.** The language is in intensive development and has no
users yet. Until then, a merge needs only the checks and tests that the change
can affect, and the full suite runs once for each version. A `v0` release without
a record of that run gets a warning instead of being refused. Remove this
paragraph at `v1.0.0`: the rules below then hold as written.

Run checks on what you touched first, then widen. Never report a pass without
running the command. A regression test must fail without the fix.

| Change | Run |
|---|---|
| Markdown in `docs/` or the root `README.md` | `bash .forgejo/ci/check-docs.sh <base branch>` |
| Other Markdown | check the commands and links it names |
| Workflows | validate the YAML, the path filters and the commands |
| Code | the block below, then the native tests it touches |

```sh
uv run ruff format --check ./src && \
uv run ruff check ./src ./tests && \
uv run pytest tests -q -m "not e2e and not performance" && \
uv run python .forgejo/ci/check-mypy.py
```

- **Analyzer, code generation or runtime changes:** run the full native e2e
  suite before the merge. PR CI does not run it. [Python CI](.forgejo/ci/README.md)
  has the commands and environment variables. A local run on the content to be
  merged is enough: start it in CI only when it did not run locally. After a
  small fix on top of a full run, repeat only the tests that the fix can affect.
- Ownership, `resume` or abort changes need AddressSanitizer tests. Use
  `run_program`, `compile_program` or `run_with_asan` from
  `tests/e2e/native_harness.py`. Fix what the sanitizer reports; a suppression
  needs its reason beside it. `SIGIL_ASAN_CACHE=<folder>` speeds up local runs.
- Changes that may affect compile time or IR size need the performance tests,
  run alone: `uv run pytest tests -q -m performance`.
- Run `tests/test_examples.py` after any lexer, parser or grammar change.
- `git diff --check` must be clean.

## Release branches

`main` holds what was released. The work for the next version goes into one
branch, `release/vX.Y.Z`, created from `main` right after the previous tag.

1. A pull request targets the release branch and is merged with **squash**: one
   commit for each pull request. Its title is the commit subject.
2. When the version is complete, set the version number on the release branch,
   run the full suite locally or with the `Sigil` workflow, and open a pull request into `main` with the result.
3. Merge that pull request with a **merge commit**, never a squash.
4. Tag the merge commit after a full run passed on it, local or by the `Sigil` workflow.

A hotfix of the released version targets `main`, is released as a new `PATCH`,
and `main` is then merged into the release branch with a merge commit.

## Commits, PRs and releases

- [Conventional Commits](https://www.conventionalcommits.org):
  `type(scope): subject`, imperative, lowercase, at most 72 characters. The body
  says why. Footers: `Refs: #NNN`, `BREAKING CHANGE: note`.
- No links to chat or agent sessions in commits or PRs.
- Forgejo does not use `gh`. Create a PR with
  `POST /api/v1/repos/<owner>/<repo>/pulls` on `git.rdenadai.dev`. Export the
  token in its own command before `curl`, which otherwise sends an empty header,
  and build the JSON with `jq`, not by hand.
- Merge only with green CI.
- Versions are `vMAJOR.MINOR.PATCH`. Before `v1.0.0`, `MINOR` rises for a feature
  or an incompatible change, `PATCH` for a fix.
- A tag publishes a release, after a full run passed on the commit: a local one,
  recorded as the status `local/full-suite`, or the `Sigil` workflow started by
  hand. A nightly run does not count. See
  [Python CI](.forgejo/ci/README.md).

## Language behavior

- An invalid operation that cannot return `Result` or `Option` prints what failed
  and why on standard error and exits with a nonzero status. An invalid index
  shows the index and the length. Test the message, the status and the normal
  case natively.
- An index out of range ends with `exit(1)`, which writes the buffers of open
  files. A broken contract or a failed `assert` aborts and drops that text.
- Generated code stops through the shared trap helpers; the runtime uses
  `sigil_report` or `sigil_report_at`, then `sigil_stop`. A bare trap is only for
  a state that no program reaches.
- Before adding a builtin or a library function, look for one that already does
  it, including pending SEPs. Prefer one source-first builtin over parallel
  names, and keep direct and piped calls equivalent
  ([SEP-029](docs/proposals/029-lazy-pipeline-operations.md)). Document inputs,
  results, evaluation order, laziness, effects and errors, and test both
  spellings and the invalid calls.

## Documentation and SEPs

Every change updates the guide, the examples and the SEP that it affects.

- `docs/lang/` may describe partial or proposed features. Label the status and
  link the SEP. Its snippets are not tests; runnable programs live in
  `docs/examples/`.
- Every runnable example has an expected status or output in
  `tests/e2e/example_expectations.json`. An incomplete one stays a strict xfail
  in `tests/test_examples.py` (`RESERVED_FEATURES`, `SEMANTIC_FAILURES`,
  `CODEGEN_FAILURES`). Feature tests name the example, not the SEP.
- New SEPs start from [TEMPLATE.md](docs/proposals/TEMPLATE.md), which gives the
  frontmatter. IDs are global and stable. Statuses and the approval flow are in
  the [lifecycle](docs/proposals/README.md#lifecycle). Approving a design and
  merging its document are separate decisions.
- Every edit of a numbered SEP appends to `## Revision history`, the last
  section, under `### Update — YYYY-MM-DD`: what changed, why, and any
  compatibility impact. Keep the body and frontmatter current as well.
- After editing indexed metadata, regenerate the index at the repository root:
  `bin/sigilc tools/sep_index.sl && tools/build/sep_index`.

## Roadmap to v1.0.0

1. Finish [SEP-122](docs/proposals/122-unified-test-api.md), then publish
   `v0.3.0`.
2. Port the Python tests to Sigil: programs grouped by topic, one file for each
   syntax error, and the exact list of diagnostics.
3. Remove Python. `pyproject.toml` becomes `sigil.toml`, and `src/` keeps
   `compiler/`, `runtime/`, `std/` and `grammar/`.
4. Implement [SEP-094](docs/proposals/094-native-dependencies.md), which SEP-111
   to SEP-115 need, then the other `accepted` SEPs.
5. Fine tuning.
