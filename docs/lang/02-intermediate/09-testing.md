# Testing

**Status: partial.** Test declarations, `assert_eq`, `assert_ne`, and the
`sigil test` runner work. Fixtures, snapshot tests, documentation tests,
`assert_matches`, `--fail-fast`, JSON results, and coverage are not available
yet. See [SEP-037](../../proposals/037-test-runner.md).

A test is a top-level `test` block with a string name. Tests live in any
source file, next to the code they check, or in separate `*_test.sl` files:

```sigil
fn add(a: int32, b: int32) -> int32:
    return a + b

test 'add sums two numbers':
    assert add(2, 3) == 5
    assert_eq(add(-1, 1), 0)
    assert_ne(add(1, 1), 3)
```

Run [`20-tests.sl`](../../examples/02-intermediate/20-tests.sl) with
`sigil test` for a complete program.

## Test declarations

A test body is checked like the body of `fn () -> None`. It can call the
module's functions, read its values, use `assert`, and `return` without a
value. `--check` and the editor report errors inside tests.

Each name may appear once per module. A test has no name that a program can
call. A normal build checks tests but leaves them out of the program.

`test` is a keyword only at the start of a top-level line followed by a string
literal. Everywhere else it is an ordinary name, so `fn test()` still works.

## Assertions

`assert_eq(actual, expected)` and `assert_ne(actual, expected)` are builtins
available in every function, not only in tests. Their two arguments must be
comparable with `==`, under the same rules: a literal adopts the type of the
other side, so `assert_eq(total, 7)` works when `total` is `int64`.

A failed assertion prints its source text and location to stderr, then aborts
the program. `assert_eq` and `assert_ne` also print both values in their
`print` form:

```text
assertion failed: assert_eq(label(1), 'n2')
  --> program.sl:6:5
  left:  n1
  right: n2
```

Each argument is evaluated once. A program can declare its own `assert_eq`
or `assert_ne`, which then replaces the builtin.

## Mocking with handlers

Install an effect handler inside a test to replace an effect, as you would
with a mock. No test-only syntax is needed:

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

See [Effects](../04-expert/01-effects.md) for handlers.

## Running tests

```sh
sigil test math_test.sl
sigil test tests/ --filter add
sigil test math_test.sl --no-capture
```

`sigilc --test <file-or-directory>` and `python -m src.main --test` take the
same options.

`sigil test` takes a file or a directory. A directory runs every `*_test.sl`
file and every `.sl` file with a top-level `test` line, in path order, and
skips hidden folders and symlinks. Each file compiles once, without its `main`, so a file
without `main` works. The runner then starts the program once per test, so a
trap or abort in one test does not stop the others.

```text
running 2 tests from math_test.sl
test add sums two numbers ... ok
test divides ... FAILED

failures:

---- divides (math_test.sl) ----
--- stderr ---
assertion failed: assert_eq(divide(6, 3), 3)
  --> math_test.sl:9:5
  left:  2
  right: 3
killed by signal SIGABRT

1 passed, 1 failed
```

The output of a test is shown only when it fails, unless `--no-capture` is
given. `--filter <text>` runs only the tests whose name contains the text.
The exit status is 0 when every selected test passes and 1 otherwise. A
compile error prints its usual diagnostics and exits with 1 before any test
runs. `sigilc --test` cannot be combined with `--check`, `--run`, or
`--format=json`.

A failed assertion and a compile error name the file, imported modules too, by its path from the
working directory, or by its absolute path when the file is outside it. Each
source folder gets its own subfolder in an absolute `--build-dir`, so files
with the same name in two folders do not share a binary. `--link-lib`,
`--link-search`, and `--link-arg` link C libraries into the test programs.

In a project, the folder that holds `sigil.toml` is the module root for test
files too, so `tests/util_test.sl` imports `lib.util` from the project root:

```toml
[package]
name = "demo"
```

Only the tests of the file being run execute. Tests in the modules it imports
are checked but not run; run those files themselves, or their folder.

[Previous: Standard math](08-standard-math.md) | [Intermediate](README.md) | Next: [Advanced](../03-advanced/README.md)
