---
sep: 037
status: proposed
proposed: 2026-09-22
approved:
implemented:
superseded-by:
---
# Built-in Test Runner

> **Status:** proposed

## Motivation

Testing should be part of the Sigil workflow rather than an external convention.
A native test runner can discover tests, report source locations, and later use
algebraic effects as the language's mocking mechanism.

## Syntax

Tests are new top-level declarations using the existing indented block syntax.
The grammar and lexer must add the `test` declaration keyword:

```sigil
test 'addition works':
    assert 1 + 1 == 2
```

The existing `assert` statement remains available. The following names are new
reserved builtins for the test runner:

```sigil
assert condition
assert_eq(actual, expected)
assert_ne(actual, expected)
assert_matches(value, pattern)
```

Runner commands are:

```text
sigil test
sigil test --filter=add
sigil test --fail-fast
sigil test --format=json
sigil test --coverage
```

## Semantics

Tests compile in the same project context as ordinary source and execute in
isolated test cases by default. The MVP discovers `tests/**/*_test.sl` and
top-level `test` declarations in project source. A failure reports the test
name, source span,
assertion expression, and expected/actual values where available. Test output
is captured unless `--no-capture` is selected.

Fixtures and snapshot tests are follow-up capabilities and must not block the
minimal runner. Documentation tests may be added once `///` comments are
preserved and extracted by the parser; they are not currently part of the AST.

Effect handlers are the intended mocking model, but test-side effect mocking is
deferred until SEP 022 is implemented. This SEP does not invent a mock
framework or reserve effect syntax prematurely.

Coverage output may initially support text and JSON. LCOV and HTML are
compatible extensions once source mapping is reliable.

## Examples

```text
sigilc test --filter=addition
running 1 test
test addition works ... ok
```

The installed public command may later be spelled `sigil test`; the current
compiler entry point is `sigilc`.

## Edge cases

- A test declaration is excluded from production builds.
- A test failure affects process exit status but does not become a compiler
  `E` diagnostic.
- Effect-based mocking remains unavailable until SEP 022 is implemented.

## Alternatives considered

- Require an external test framework. Rejected because test discovery and
  diagnostics are core compiler workflow concerns.
- Make every assertion a special language keyword. Rejected; assertion helpers
  keep the language surface small and support normal function calls.

## Open questions

- Whether tests live in source files, dedicated `tests/` files, or both.
- Whether test declarations are available in production builds.
- How fixture teardown interacts with future regions and linear values.

## Status

The test runner is proposed. The MVP should implement discovery, assertions,
filtering, exit status, and human/JSON output before fixtures, snapshots, or
effect mocking.

## See also

- [Functions and Lambdas](007-functions.md)
- [Effects](022-effects.md)
- [Regions and Cleanup](024-regions.md)
- [Language reference](../lang/README.md)
- [SEP index](README.md#sep-index)
