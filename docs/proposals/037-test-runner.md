---
sep: 037
status: implemented
proposed: 2026-09-22
approved: 2026-12-18
implemented: 2026-12-18
superseded-by:
categories: [testing, toolchain]
depends-on: [007]
related: [039, 054]
---
# Built-in Test Runner

> **Status:** implemented. Test declarations, `assert_eq`, `assert_ne`,
> `assert_matches`, located `assert` failures, and the `sigil test` runner
> with `--filter`, `--no-capture`, `--fail-fast`, `--sanitize=address`, and JSON results work end to
> end, including async test bodies. Fixtures, snapshot tests, documentation
> tests, and coverage are follow-ups for new SEPs.

**Guide:** [Testing](../lang/02-intermediate/09-testing.md), [`sigil test`](../lang/tools/README.md#sigil-test). **Example:** [`20-tests.sl`](../examples/02-intermediate/20-tests.sl).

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

`assert_matches` reads its second argument as a `match` pattern, not as an
expression:

```sigil
test 'parse returns a number':
    assert_matches(parse('7'), Ok(7))
    assert_matches(parse('x'), Err(_))
```

Runner commands are:

```text
sigil test <file-or-directory>
sigil test <file-or-directory> --filter=add
sigil test <file-or-directory> --no-capture
sigil test <file-or-directory> --fail-fast
sigil test <file-or-directory> --format=json
sigil test <file-or-directory> --sanitize=address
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

A test that passed fails when it leaves objects that nothing can reach
([SEP-092](092-weak-references.md#finding-cycles)).

A failed `assert` prints `assertion failed:`, its source text, and its
location to stderr, then aborts. `assert_eq` and `assert_ne` accept exactly
what `==` and `!=` accept, literal adoption included. Each argument is
evaluated once. On failure they also print both values in their `print` form.
They are builtins available in every function, and a program can declare its
own function with either name.

`assert_matches(value, pattern)` evaluates the value once and tests it
against the pattern like one arm of a `match`. Every pattern form is
accepted. There is no guard, and the pattern's bindings end with the call.
A pattern cannot perform an effect, because effect lowering rewrites only the
value; bind an effectful result with `let` first. `assert_matches` cannot be a
pipe stage, since a pipe supplies only the first argument.
The pattern must fit the value's type, as in a `match`. Because the parser
reads the second argument as a pattern, a call to `assert_matches` always
means the builtin; calling a program function of that name is an error. On
failure it prints the call and its location, the value in its `print` form
when `print` accepts its type, and the pattern's source text, then aborts:

```text
assertion failed: assert_matches(tokens, [_])
  --> lexer_test.sl:4:5
  value:   [a1, b]
  pattern: [_]
```

The runner prints one line per test (`ok` or `FAILED`), the captured output
and exit status of each failing test, and a summary `N passed, M failed`. Test
output is captured and shown only for failing tests unless `--no-capture` is
selected. `--filter` runs only the tests whose name contains its text. `--fail-fast`
stops after the first failing test, then prints the failures and the summary
as usual. The exit status is 0 when every selected test passes and 1
otherwise. A compile error keeps its normal diagnostics and exit status, and
no test runs.

`--format=json` replaces the text report with one JSON envelope on stdout:

```json
{
  "schema": "sigilc.tests/1",
  "results": [
    {"file": "tests/math_test.sl", "name": "adds", "status": "pass",
     "exit": 0, "stdout": "", "stderr": "", "message": null}
  ],
  "diagnostics": []
}
```

`results` holds one object per test that ran, in run order. `status` is
`pass` or `fail`. `exit` is the process exit status, a negative signal number
when a signal killed the test, and `null` when it timed out. `stdout` and
`stderr` hold the captured output of every test, passing or not. `message`
says how a failing test ended, in the words of the text report, such as
`killed by signal SIGABRT` or `timed out after 60s`; it is `null` for a pass.
It is a field of its own so that a test's stderr holds only what the program
wrote. `file` is the path from the working directory. A compile error fills
`diagnostics` with `sigilc.diagnostics/1` diagnostic objects, and `results`
stays empty. Errors that are not diagnostics, such as a missing file, a code
generation error, or a failed `opt`, `llc`, or link, go to stderr; the
envelope is still written, with empty `results` and `diagnostics`. A test with parameters also has a `property` object (SEP-054). The exit status
follows the text report. JSON output always captures
test output, so `--no-capture` with `--format=json` is rejected. The
`sigilc.diagnostics/1` envelope of `--check` does not change.

A test body that uses `await` or the builtin `spawn` runs under the executor,
like an async `main`.

### Memory errors

`--sanitize=address` is for `unsafe:` blocks and the C code that they call (#625). It works on Linux.

- LLVM's `opt` adds the checks of AddressSanitizer to the generated code, after `-O3` with `--optimize`.
- The C runtime and the C files of `--link-arg` are compiled with AddressSanitizer and UndefinedBehaviorSanitizer. The
  second one costs no option of its own: a program that wants one check of C code wants both.
- The objects of both kinds of build stay in the same caches with different keys. A normal build does not change.
- A finding ends the program with status 99, so a failed test looks the same in the text and in the JSON report. In a
  property test, it is the failure of a case, and is shrunk like any other. A leak is known only after the
  last case, so its report has no counterexample.
- Without `opt`, or without the libraries of the C compiler, no test runs, and the error says what to install.

Two searches look at what a test leaves behind, and each thing is reported once. The search for unreachable objects
([SEP-092](092-weak-references.md#finding-cycles)) speaks about objects of classes, because it can name them and give
advice, and a test can allow them. The leak checker of AddressSanitizer speaks about everything else: memory of C, and
workers, whose objects the first search does not count. No code decides this: the table of living objects refers to all of
them, so the leak checker finds nothing that is lost.

There is no value `undefined` or `thread` until somebody needs one alone. A run of a normal program has no such option:
the tests are where a program looks for its errors.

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

These move to SEPs of their own; except for the first, they are not yet written:

- Tests with parameters and generated values:
  [SEP-054](054-property-based-testing.md), implemented.
- Fixtures and fixture teardown. Teardown waits for SEP-024 regions, which
  decide how cleanup interacts with linear values.
- Snapshot tests.
- Documentation tests, once the parser keeps `///` comments in the AST.
- Coverage, with line counters inserted in test mode. Text and JSON output
  first; LCOV and HTML once source mapping is reliable.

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
- `--test` with `--format=json` writes `sigilc.tests/1`, a schema of its own
  next to `sigilc.diagnostics/1`, which does not change.
- `--fail-fast` with `--filter` stops at the first failing selected test.
- `assert_matches(value, _)` and other irrefutable patterns always pass.
- A trap such as an integer division by zero loses output the test buffered
  before it. A failed assertion flushes that output first.

## Alternatives considered

- Require an external test framework. Rejected because test discovery and
  diagnostics are core compiler workflow concerns.
- Make every assertion a special language keyword. Rejected; assertion helpers
  keep the language surface small and support normal function calls.
- Make `test` a hard keyword. Rejected because existing code uses `test` as a
  name.

## Resolved questions

- JSON test results use a new schema, `sigilc.tests/1`, next to
  `sigilc.diagnostics/1`.
- Fixture teardown and regions are deferred to the fixtures SEP, after
  SEP-024.

## Status

Implemented: the `test` declaration through parser, analyzer, and codegen,
`assert_eq`, `assert_ne`, `assert_matches`, located `assert` failures, and the
`sigil test` runner with discovery, isolation, `--filter`, `--no-capture`,
`--fail-fast`, `--sanitize=address`, `sigilc.tests/1` JSON results, and exit status. In a project,
the folder that holds `sigil.toml` is the module root of test files.

Follow-ups for new SEPs: fixtures and teardown, snapshot tests, documentation
tests, and coverage.

## See also

- [Testing](../lang/02-intermediate/09-testing.md)
- [Functions and Lambdas](007-functions.md)
- [Effects](022-effects.md)
- [Regions and Cleanup](024-regions.md)
- [Language reference](../lang/README.md)
- [SEP index](README.md#sep-index)

## Revision history

### Update — 2026-12-28

- Linked the test runner to function declarations, package tooling and property-based
  testing.

### Update — 2026-12-30

- Renamed the section of settled questions.
