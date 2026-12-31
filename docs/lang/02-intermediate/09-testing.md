# Testing

**Status: implemented.** Test declarations, `assert_eq`, `assert_ne`,
`assert_matches`, and the `sigil test` runner with `--fail-fast` and JSON
results work, including test bodies that use `await` or `spawn`, and so do
[property tests](#property-tests) and
[checks of C memory](#memory-errors-of-c-code). Fixtures,
snapshot tests, documentation tests, and coverage are not available yet. See
[SEP-037](../../proposals/037-test-runner.md).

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

A test body that uses `await` or `spawn` runs on the executor, like an
`async fn main`:

```sigil
async fn square(value: int32) -> int32:
    return value * value

test 'square awaits':
    assert_eq(await square(3), 9)
    let task = spawn(square(4))
    assert_eq(await task, 16)
```

A test can take the values of providers with `@inject`, with setup and release
around each run. See [injection in tests](12-injection.md#tests).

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

`assert_matches(value, pattern)` checks a value against a `match` pattern.
The second argument is a pattern, not an expression, so any arm pattern
works:

```sigil
test 'parse_digit returns a Result':
    assert_matches(parse_digit('7'), Ok(7))
    assert_matches(parse_digit('x'), Err(_))
    assert_matches(tokens, ['let', ...rest])
```

The pattern takes no guard, and its bindings end with the call. It cannot
perform an effect: bind an effectful result with `let` first. A pipe cannot
end in `assert_matches`, because the pattern must be written in the call. On failure it
prints the value in its `print` form, when `print` accepts the type, and the
pattern as written:

```text
assertion failed: assert_matches(tokens, [_])
  --> lexer_test.sl:4:5
  value:   [a1, b]
  pattern: [_]
```

Because its second argument is a pattern, `assert_matches` always means the
builtin. Calling a program function with that name is an error.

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

## Property tests

A test with parameters states a fact about every value. The runner calls it with
100 generated ones:

```sigil
fn sorted_copy(items: list[int32]) -> list[int32]:
    let seen: set[int32] = {}
    let out: list[int32] = []
    for item in items:
        if seen.add(item):
            out.append(item)
    out.sort()
    return out

test 'sorting keeps every number'(items: list[int32]):
    assert_eq(sorted_copy(items).len(), items.len())
```

`sorted_copy` loses repeated numbers. The runner finds a list that shows it, then
looks for the simplest one:

```text
---- sorting keeps every number (sort_test.sl) ----
property failed after 11 cases, shrunk 5 times
counterexample: items = [0, 0]
reproduce: sigil test sort_test.sl --filter='sorting keeps every number' --seed 42
--- stderr ---
assertion failed: assert_eq(sorted_copy(items).len(), items.len())
  --> sort_test.sl:11:5
  left:  1
  right: 2
killed by signal SIGABRT
```

The output is that of the simplest case, so a `print` in the test shows more about
it. A trap or a crash fails like an assertion, and so does a case that takes more
than 10 seconds.

Good properties compare two ways to get one answer, or undo what was done:
`parse(format(value))` is `value`, sorting twice changes nothing, a fast function
agrees with a slow and simple one. Avoid repeating the code under test.

Some failures need one exact number, which random values almost never hit. With the
solver z3 installed, `sigil test --verify` also asks it for arguments that make the test
fail, and runs them first. This works for the code that
[static verification](../04-expert/17-static-verification.md#what-it-can-follow) can follow.

### Where the values come from

| Type | Values |
|---|---|
| integers, `byte` | small numbers, both ends of the range, and any others |
| `float32`, `float64` | whole numbers, fractions, `-0.0`, infinities, very large and small ones; never NaN |
| `bool`, `char`, `string` | mostly ASCII, with some line ends, accents, emoji, and NUL characters |
| `list`, `set`, `map` | empty at first, up to 99 elements in later cases |
| `tuple[T, ...]` | the same, but with at least one element |
| `array`, `tuple`, `Option`, `Result`, `Union` | made of the types above |
| a [refinement type](../04-expert/15-refinement-types.md) of one of these | only values that satisfy the condition |

Any other type needs a generator after `from`. That is an expression, usually a call
of a function that performs `Draw` from [`std.language.testing`](../std/language/testing.md):

```sigil
from std.language.testing import Draw

fn dice() -> int32 & {Draw}:
    return perform Draw.int32(1, 6)

test 'a throw is never 0'(first: int32 from dice(), second: int32 from dice()):
    assert first * second > 0
```

A literal takes the type of the parameter: `size: int8 from 3`. A function that makes an
`Option[T]` or a `Union[T, ...]` must return that type, not `T`.

A refinement type is the shortest way to say which values a test needs:

```sigil
type Port = int32 where 1 <= value <= 65535

test 'an address names its port'(port: Port):
    assert port > 0
```

The generator reads limits like these, those of `len(value)`, and `value % 2 == 0`.
A limit can be a constant, as in `value < LIMIT`.
With another condition it makes values until one is valid. When almost none is, the test
fails with `could not generate valid values`, and needs a generator.

This also suits a function with a [`requires`](../04-expert/14-contracts.md): a call that
breaks it fails the test, so give the parameter a type that keeps to it.

Without a generator, a parameter of a type that is not in the table is error `E0396`. Run
[`20b-property-tests.sl`](../../examples/02-intermediate/20b-property-tests.sl) for a
complete program.

### Run a case again

The first line of the report names the seed. With `--seed`, the same cases come up
again, on any machine. `--cases 10000` tries more of them.

A failing case is also saved beside the test binary in the build folder. The next run
without `--seed` starts with it, until it passes. Its report gives the command without a
seed, because after an edit of the test the old seed may give other cases.

The values in a report are Sigil expressions. To keep a case as a test of its own, paste
them: `let ratio: float64 = -0.0`, or `float64('inf')` for an infinity. An object of a
class prints only as the name of its class.

One case may take 10 seconds, and the search for a smaller one 60 seconds. A case that
draws 65,536 values or more is reported as it is.

A case that fails, and then passes when it runs again on its own, is reported as
**flaky**. All cases run in one process, so it may depend on a global variable that an
earlier case changed, or on something outside the test, such as a file.

## Objects left behind

Two objects that refer to each other are never freed. When a test passes, the runner looks for
objects that are still there and that nothing in the program can reach. Then the test fails:

```sigil
class Person:
    pub friends: list[Person] = []

test 'friends':
    let ana = Person()
    let rui = Person()
    ana.friends.append(rui)
    rui.friends.append(ana)
```

```text
2 objects are left that nothing can reach: 2 Person
help: objects that refer to each other are never freed; use `Weak` of std.language.weak for one direction, or call `allow_cycles()` of std.language.testing
```

The count includes what only these objects refer to, but no `Weak`. What a module variable reaches is in use, not left.
Use a [`Weak`](../std/language/weak.md) for one direction. A test that wants the cycle calls
`allow_cycles()` of [`std.language.testing`](../std/language/testing.md#objects-left-behind) anywhere in its body.

A test that fails for another reason shows only that. Objects of other
[workers](../04-expert/16-workers.md) are not counted, and neither are those that a paused generator
holds. When the search takes more than 5 seconds, the test passes with a `note:` under its name that
says so. An ordinary program does not count anything, and does not get slower.

## Memory errors of C code

In an [`unsafe:` block](../04-expert/09-c-ffi.md#read-and-write-c-memory), and in the C functions that it
calls, a wrong access can go unnoticed. On Linux, `--sanitize=address` looks for it while the tests run:

```sh
sigil test parser_test.sl --sanitize=address --link-arg=parser.c
```

```text
---- the last number (parser_test.sl) ----
--- stderr ---
==2590158==ERROR: AddressSanitizer: heap-buffer-overflow on address 0x718319de001c ...
READ of size 4 at 0x718319de001c thread T0
    #0 0x0000004803f4 in third parser.c:4
...
SUMMARY: AddressSanitizer: heap-buffer-overflow parser.c:4 in third
exit status 99
```

A finding ends the test, which fails with status 99. The checks are:

- an access outside a block of memory, or after `free`, a second `free`, and a `NULL` pointer;
- memory that C code allocated and nobody freed;
- undefined behavior in C, such as a shift by 40 bits of an `int32_t`.

C files after `--link-arg` get all the checks, and a report names their lines. For Sigil code it names the function. A
library from `--link-lib`, or a `.o` file, is not compiled again: there, only calls such as `free` and `memcpy` are
checked. Memory that was allocated but never written is not checked. With `--optimize`, LLVM can remove
a wrong access before the checks are added, so look for errors without it.

Each kind of error has one report. [Objects left behind](#objects-left-behind) are named by class, as in every run, and
the leak report leaves them out, with all that they hold. A cycle that `allow_cycles()` permits is no leak either. Only a
cycle in another worker, which the first search does not see, is a leak.

The native Linux bundle includes `sigil.runtime.asan.a`. The compiler runs the LLVM AddressSanitizer pass in its
own process and links tests with that archive. Use `SIGIL_SANITIZED_RUNTIME_ARCHIVE` to point to an instrumented
archive stored elsewhere. The Python compiler uses `opt` and builds its own instrumented runtime.

Both compilers need the C driver's sanitizer libraries. Fedora provides them in `libasan` and `libubsan`. On
Debian and Ubuntu they come with `gcc`. `ASAN_OPTIONS` and `UBSAN_OPTIONS` change the
[options of the sanitizers](https://github.com/google/sanitizers/wiki/AddressSanitizerFlags).

## Running tests

```sh
sigil test math_test.sl
sigil test tests/ --filter add
sigil test math_test.sl --no-capture
sigil test tests/ --fail-fast
sigil test tests/ --format=json
sigil test tests/ --sanitize=address
```

`sigilc --test <file-or-directory>` takes the same options.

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
`--fail-fast` stops after the first failing test and still prints the
failures and the summary. The exit status is 0 when every selected test
passes and 1 otherwise. A compile error prints its usual diagnostics and
exits with 1 before any test runs. `sigilc --test` cannot be combined with
`--check` or `--run`.

`--format=json` prints one JSON object on stdout instead of the text report:

```json
{
  "schema": "sigilc.tests/1",
  "results": [
    {"file": "tests/math_test.sl", "name": "divides", "status": "fail",
     "exit": -6, "stdout": "", "stderr": "assertion failed: ...",
     "message": "killed by signal SIGABRT"}
  ],
  "diagnostics": []
}
```

Each test that ran has one result. `status` is `pass` or `fail`. `exit` is the
exit status, a negative signal number when a signal killed the test, and
`null` after a timeout. `message` says how a failing test ended, such as
`timed out after 60s`, and is `null` for a pass. Captured output is kept for
every test. A property test also has a `property` object with its `seed`, its
number of `cases` and `shrinks`, its `counterexample` as a map from parameter to value
or `null`, `flaky`, and `saved`, which is `true` for a case that an earlier run saved.
Its captured output is the last 64 KB. A compile error goes in `diagnostics`, in the same shape as
`--check --format=json` diagnostics, and no test runs. Other errors, such as a
missing file or a failed link, go to stderr, and stdout still holds an
envelope with empty `results`. `--no-capture` cannot be combined with `--format=json`.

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

[Previous: Files](08-files.md) | [Intermediate](README.md) | Next: [Packages](10-packages.md)

Designed in: [SEP-037: Built-in Test Runner](../../proposals/037-test-runner.md), [SEP-054: Property-Based Testing](../../proposals/054-property-based-testing.md), [SEP-092: Weak References](../../proposals/092-weak-references.md).
