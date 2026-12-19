---
sep: 037
status: partial
proposed: 2026-09-22
approved: 2026-12-18
implemented:
superseded-by:
---
# Built-in Test Runner

> **Status:** partial. Test declarations, `assert_eq`, `assert_ne`, located
> `assert` failures, and the `sigil test` runner with `--filter` and
> `--no-capture` work end to end. `assert_matches`, `--fail-fast`, JSON
> results, coverage, fixtures, snapshot tests, and documentation tests remain.
> See [Testing](../lang/02-intermediate/09-testing.md).

## Motivation

Testing should be part of the Sigil workflow rather than an external convention.
A native test runner can discover tests, report source locations, and use
algebraic effects as the language's mocking mechanism.

## Syntax

Tests are new top-level declarations using the existing indented block syntax:

```sigil
test 'addition works':
    assert 1 + 1 == 2
```

`test` is a contextual keyword. Only a top-level `test` followed by a string
literal starts a test declaration; everywhere else `test` stays an ordinary
identifier. Existing programs and tests use `test` as a function and effect
operation name, so a hard keyword would break them. A `test` declaration
inside a block is a parse error.

The existing `assert` statement remains available. The following names are new
builtins:

```sigil
assert condition
assert_eq(actual, expected)
assert_ne(actual, expected)
assert_matches(value, pattern)
```

`assert_eq` and `assert_ne` are implemented; `assert_matches` is not.

Runner commands are:

```text
sigil test <file-or-directory>
sigil test <file-or-directory> --filter=add
sigil test <file-or-directory> --no-capture
sigil test <file-or-directory> --fail-fast      (not implemented)
sigil test <file-or-directory> --format=json    (rejected for now)
sigil test <file-or-directory> --coverage       (not implemented)
```

`sigilc --test <file-or-directory>` takes the same options.

## Semantics

Tests live in any source file, as top-level `test` blocks, and in dedicated
`*_test.sl` files. Given a file, the runner runs that file's tests. Given a
directory, it runs every `*_test.sl` file and every `.sl` file with a
top-level `test` line under it, in path order, skipping hidden folders. Only
the tests of each file being run execute; tests in modules it imports are
checked but not run.

Test declarations are always parsed and analyzed, so `--check` and the editor
report errors inside them. A test body is checked like the body of
`fn () -> None`: it may call module functions, read module values, use
`assert`, `handle`, and `return` without a value. A test has no name a
program can call. Duplicate test names in one module are a semantic error.

A normal build leaves test declarations out of the program. Test mode compiles
each file once into one native binary whose `main` runs module initialization,
then the test whose index is its first argument. The file's own `main` is not
emitted, so a file without `main` works. The runner starts the binary once per
test, so a trap or abort in one test does not stop the others.

A failed `assert` prints `assertion failed:`, its source text, and its
location to stderr, then aborts. `assert_eq` and `assert_ne` accept exactly
what `==` and `!=` accept, literal adoption included. Each argument is
evaluated once. On failure they also print both values in their `print` form.
They are builtins available in every function, and a program can declare its
own function with either name.

The runner prints one line per test (`ok` or `FAILED`), the captured output
and exit status of each failing test, and a summary `N passed, M failed`. Test
output is captured and shown only for failing tests unless `--no-capture` is
selected. `--filter` runs only the tests whose name contains its text. The
exit status is 0 when every selected test passes and 1 otherwise. A compile
error keeps its normal diagnostics and exit status, and no test runs.

### Mocking

Effect handlers are the mocking model. A test installs a handler with the
existing `handle` syntax inside its body. There is no test-only mocking syntax:

```sigil
effect Clock:
    fn now() -> int32:
        ...

fn elapsed(start: int32) -> int32 & {Clock}:
    return perform Clock.now() - start

test 'a handler mocks the clock':
    let seconds: int32 = handle elapsed(10):
        effect Clock.now() => resume 25
    assert_eq(seconds, 15)
```

### Follow-ups

Fixtures, fixture teardown, snapshot tests, documentation tests, and coverage
are outside the MVP. Fixtures and snapshot tests must not block the minimal
runner. Documentation tests may be added once `///` comments are preserved and
extracted by the parser; they are not currently part of the AST. Coverage
output may initially support text and JSON. LCOV and HTML are compatible
extensions once source mapping is reliable.

## Examples

```text
sigil test math_test.sl --filter=addition
running 1 test from math_test.sl
test addition works ... ok

1 passed, 0 failed
```

`sigil test` is the public spelling (SEP-039); `sigilc --test` and
`python -m src.main --test` remain.
[`20-tests.sl`](../examples/02-intermediate/20-tests.sl) is the runnable
coverage program.

## Edge cases

- A test declaration is excluded from production builds.
- A test failure affects process exit status but does not become a compiler
  `E` diagnostic.
- `--test` with `--format=json` is rejected: the diagnostics envelope has no
  place for test results, and its schema does not change for this SEP.
- A trap such as an integer division by zero loses output the test buffered
  before it. A failed assertion flushes that output first.

## Alternatives considered

- Require an external test framework. Rejected because test discovery and
  diagnostics are core compiler workflow concerns.
- Make every assertion a special language keyword. Rejected; assertion helpers
  keep the language surface small and support normal function calls.
- Make `test` a hard keyword. Rejected because existing code uses `test` as a
  name.

## Open questions

- How fixture teardown interacts with future regions and linear values.
- How JSON test results are reported: a new schema next to
  `sigilc.diagnostics/1`, or a new version of it.

## Status

Implemented: the `test` declaration through parser, analyzer, and codegen,
`assert_eq`, `assert_ne`, located `assert` failures, and the `sigil test`
runner with discovery, isolation, `--filter`, `--no-capture`, and exit status.
In a project, the folder that holds `sigil.toml` is the module root of test
files.

Missing: `assert_matches`, `--fail-fast`, JSON results, coverage, fixtures,
snapshot tests, and documentation tests.

## See also

- [Testing](../lang/02-intermediate/09-testing.md)
- [Functions and Lambdas](007-functions.md)
- [Effects](022-effects.md)
- [Regions and Cleanup](024-regions.md)
- [Language reference](../lang/README.md)
- [SEP index](README.md#sep-index)
