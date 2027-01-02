# Testing

**Status: implemented.** Test declarations, the forms of `assert`, and the `sigil test` runner with `--fail-fast` and JSON
results work, including test bodies that use `await` or `spawn`, and so do
[property tests](#property-tests) and
[checks of C memory](#memory-errors-of-c-code), [rows](#rows-and-explicit-cases),
[shared fixtures](#shared-fixtures), [settings](#test-settings) and [coverage](#coverage).
[Providers injected with `@inject`](12-injection.md) set up and release what a test needs. Snapshot
tests and documentation tests are not available yet. See
[SEP-037](../../proposals/037-test-runner.md).

A test is a top-level `test` block with a string name. Tests live in any
source file, next to the code they check, or in separate `*_test.sl` files:

```sigil
fn add(a: int32, b: int32) -> int32:
    return a + b

test 'add sums two numbers':
    assert add(2, 3) == 5
    assert add(-1, 1) == 0
    assert add(1, 1) != 3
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
    assert (await square(3)) == 9
    let task = spawn(square(4))
    assert (await task) == 16
```

A test can take the values of providers with `@inject`, with setup and release
around each run. See [injection in tests](12-injection.md#tests).

## Cleanup of a failed test

A failed assertion in a test runs the `finally` blocks around it, innermost
first, in the function that fails and in those that call it. In an async test it
first cancels the other Tasks of the test and runs them to their end, so that
their `finally` blocks and asynchronous releases run. Then the Task that failed
ends as a cancelled one: the Tasks that wait for it run their `finally` blocks,
and no other statement of theirs. A cleanup that cannot end is reported as
`cleanup did not complete`, and the time limit of the runner covers one that
hangs.

A generator that fails runs its own `finally` blocks, but not those of the code
that reads it.

## Assertions

`assert` is a statement, available in every function and not only in tests.

```text
assert condition
assert actual matches pattern
assert condition, 'message'
```

A condition is a `bool`. A failed assertion prints its source text and its
location to stderr, then aborts the program. The message is printed under
them. It is a plain string literal: an interpolated template is an error.

### Comparisons

When the condition is a comparison (`==`, `!=`, `<`, `<=`, `>` or `>=`), the
report shows both operands:

```text
assertion failed: assert label(1) == 'n2', 'second label'
  --> program.sl:6:5
  message: second label
  left:  n1
  right: n2
  first difference at index 1: left 'n1', right 'n2'
```

A failed `==` of two strings or of two lists also shows the first index where
they differ, with a short excerpt of each side. For a list with no item at
that index the report says `no item`.

A chain such as `0 <= index < items.len()` stops at the first pair that fails,
reports that pair and does not evaluate the operands after it. A condition
joined with `and`, `or` or `not` reports no operands: write one `assert` for
each part to see them.

A value is shown in its `print` form, cut after 200 characters. A value that
`print` does not accept shows as its type. Each operand is evaluated once, and
the text of a value is built only when the assertion fails.

`await` and `try` take everything after them, so an awaited operand of a
comparison needs parentheses: `assert (await square(3)) == 9`.

### Patterns

`assert value matches pattern` checks a value against a `match` pattern, so
any arm pattern works:

```sigil
test 'parse_digit returns a Result':
    assert parse_digit('7') matches Ok(7)
    assert parse_digit('x') matches Err(_)
    assert tokens matches ['let', ...rest]
```

The pattern takes no guard, and its bindings end with the statement. It cannot
perform an effect: bind an effectful result with `let` first. `matches` is a
keyword only after the condition of an `assert`.

```text
assertion failed: assert tokens matches [_]
  --> lexer_test.sl:4:5
  value:   [a1, b]
  pattern: [_]
```

### In a match arm

An arm of a `match` statement can be an assertion. An arm of a `match` that
gives a value, and the body of a lambda, cannot.

```sigil
match parse_digit('7'):
    Ok(digit) => assert digit == 7, 'seven'
    Err(_) => assert false, 'a digit was expected'
```

The builtins `assert_eq`, `assert_ne` and `assert_matches` were removed: write
`assert a == b`, `assert a != b` and `assert value matches pattern`. The three
names are free for a program to declare.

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
    assert seconds == 15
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
    assert sorted_copy(items).len() == items.len()
```

`sorted_copy` loses repeated numbers. The runner finds a list that shows it, then
looks for the simplest one:

```text
---- sorting keeps every number (sort_test.sl) ----
property failed after 11 cases, shrunk 5 times
counterexample: items = [0, 0]
reproduce: sigil test sort_test.sl --filter='sorting keeps every number' --seed 42
--- stderr ---
assertion failed: assert sorted_copy(items).len() == items.len()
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

## Rows and explicit cases

**Available in the compiler written in Sigil.** `@parametrize` runs a test once for each item of
a list, an array or a map, and each item has its own result:

```sigil
@parametrize({'two prices': (100, 20, 120), 'free item': (0, 50, 50)})
test 'cart total'(a: int32, b: int32, expected: int32):
    assert a + b == expected
```

```text
test cart total[two prices] ... ok
test cart total[free item] ... ok
```

A map names its rows with its keys, in the order of the keys. A list or an array names them by
position, such as `cart total[0]`. Filter the full name to run one row:
`--filter='cart total[free item]'`. A failed row prints its values.

Each item binds the parameters that nothing else binds: those without `@inject`, `from` or a
generator of `@given`. One parameter takes the whole item. Several take a tuple, in their order.
`@parametrize(name=source)` gives the whole item to one parameter, and the other
parameters are generated. A test with a generated parameter is a property: each row runs the
usual number of cases and keeps its own counterexample.

`@case(source)` runs given values before the generated ones of a property test. The items bind
like rows. A test may have several `@case`, which run in the order they are written:

```sigil
fn quantity() -> int32 & {Draw}:
    return perform Draw.int32(1, 9)

@given(count=quantity())
@case([1, 9])
test 'an order has items'(count: int32):
    assert count > 0
```

`@given(name=generator)` is another way to write `name: T from generator`. A plain `@given` is
not written: parameters without a source are generated already.

A test takes at most one `@parametrize` and one `@given`. Both can be combined with `@inject`, and every
row and case then builds and releases its own values.

A source is an expression of the module: a literal, a constant, or a call. It cannot use the
parameters of the test. It is evaluated in the process that finds the rows and again in each
process that runs one. When the items differ between two of those runs, the test fails, so a
source must not depend on the clock, on random numbers or on a file that a test changes. The
items are compared by value, not by their printed text: `['a, b']` and `['a', 'b']` differ, and
so do `1` and `'1'` of a union.

A source can also be an `Iterator[T]`, such as a generator or a lazy pipeline. Its items are
named by position, as those of a list:

```sigil
fn squares() -> Iterator[int32]:
    for n in 1..4:
        yield n * n

@parametrize(squares())
test 'a square is positive'(n: int32):
    assert n > 0
```

The source must make a new cursor every time, so a cursor in a module, or one that a function
keeps and returns again, fails the run. The cursor ends at its first `Ok(None)`. An error of the
cursor fails the run, also after it gave items. A cursor is read only up to the first item over
the limits below, so an endless one fails with that message, and one that gives nothing at all
ends at the time limit of discovery, 60 seconds.

An item is a value: numbers, strings, tuples, records, enums, `Option`, `Result`, unions,
arrays, lists, sets and maps of these. It is frozen when it is read, and each run of the test
gets its own copy, which it can change. An object of a class, a handle, a function, an iterator
or a task cannot be in an item, and neither can one list, set, map or array twice.

A test has at most 10000 rows and 10000 explicit cases, and 64 MiB of encoded items. An empty
source fails, and two rows cannot have the same name. A failed row shows its values as Sigil
writes them, such as `inputs: name, size = ('a', 3)`.

With `--verify` the solver is asked once for each row, with the values of the row. It binds
whole numbers, booleans, bytes and characters, and gives no value to a fixture. A row with
another kind of fixed value, a test with `from` or `@given`, and a body that the solver cannot
read run as usual, after a line on stderr that says why the row was not asked.

A test with fixtures but no rows is searched the same way: the solver chooses the generated
parameters and gives no value to a fixture. When it cannot ask, for example because the body
reads a member of an object or the test has `from` or `@given`, a line on stderr says why.

Run [`20c-table-tests.sl`](../../examples/02-intermediate/20c-table-tests.sl) with `sigil test`.

## Shared fixtures

A `conftest.sl` file holds [providers](12-injection.md) and generators for several test files:

```sigil
# tests/conftest.sl
export fn cart() -> list[int32]:
    let items: list[int32] = []
    return items
```

```sigil
# tests/cart_test.sl needs no import
@inject(cart)
test 'a new cart is empty'(cart: list[int32]):
    assert cart.len() == 0
```

A test file sees the exported functions of each `conftest.sl` from its folder up to the folder
that holds `sigil.toml`. Without a project, only its own folder is read. The nearest file wins,
and a name of the test file wins over all of them. The names work only in `@inject`,
`@parametrize`, `@given`, `@case` and after `from`. A test body that calls one must import it.
A `conftest.sl` holds declarations and no statements.

## Test settings

The `[test]` table of `sigil.toml` sets defaults for the tests of a project:

```toml
[test]
config = "tests/settings.toml"   # optional: one more file of settings
fail_fast = false
capture = true
timeout = 5000                   # milliseconds for each test, property case or row

[test.property]
cases = 100
max_shrinks = 512
replay = true
# seed = "18446744073709551615"  # a string keeps a large number exact

[test.profile.ci]
fail_fast = true

[test.profile.ci.property]
cases = 1000
```

The external file uses the same keys without the `test.` prefix, and cannot name another one.
A later value wins over an earlier one: the defaults, the external file, `sigil.toml`, the
profile of the external file, the profile of `sigil.toml`, and the command line.
`sigil test --profile ci` chooses a profile, and the failure report names it.

`--seed S` sets the seed and turns the replay of saved failures off. `--random-seed` ignores a
seed of the settings, and `--replay` and `--no-replay` override `replay`. `--seed` cannot be
combined with `--replay` or `--random-seed`. `--format=json` always captures the output of the
tests.

An unknown key or profile and a value of the wrong type or range stop the run before any test.
`[test.coverage]` holds the [coverage](#coverage) settings. A file outside a project has no
settings.

## Coverage

`sigil test --cov` reports which lines of the Sigil source ran. Only the compiler written in Sigil
has it. A line that ran was not necessarily checked by an assertion.

```sh
sigil test price.sl --cov --cov-branch --cov-report=term-missing
```

```text
File        Lines   Covered  Branches   Covered    Missing
price.sl      2/3    66.67%      1/2    50.00%    4, 2:false
TOTAL         2/3    66.67%      1/2    50.00%
```

This is the report for a single test that passes `free=true`.
[`20d-coverage.sl`](../../examples/02-intermediate/20d-coverage.sl) has both tests and reaches 100%.

| Option | Effect |
| --- | --- |
| `--cov` | Measures the modules of the project that the tests use |
| `--cov=PATH` | Measures a file or a folder instead, also the modules that no test imports; repeatable |
| `--cov-branch` | Also measures the outcomes of each decision |
| `--cov-report=REPORT` | `term` (default), `term-missing`, `html[:DIR]`, `json[:FILE]` or `lcov[:FILE]`; repeatable |
| `--cov-fail-under=P` | Fails the run below `P` percent of lines |
| `--cov-branch-fail-under=P` | Fails the run below `P` percent of branches |
| `--no-cov` | Turns off the coverage that the settings ask for |

The same choices go in `sigil.toml`, also in a profile. Paths there start at the project root,
and the bare reports go to `build/coverage/`, `build/coverage.json` and `build/coverage.info`.

```toml
[test.coverage]
enabled = true
branch = true
source = ["src"]
exclude = ["src/generated"]
fail_under = 85
branch_fail_under = 75
reports = ["term-missing", "html"]
```

**What counts.** The first line of each executable statement and condition. Test bodies,
`*_test.sl` files, `conftest.sl`, signatures, type declarations and the standard library do not
count. `--cov-branch` measures both outcomes of `if`, loop conditions and `? :`, entry and
exhaustion of `for`, each `match` arm and its guard, both outcomes of `and`, `or` and `??`, and
success and propagation of `try`. A condition written as `true` or `false`, as in `loop true`,
is not a decision, and neither is `and` or `or` on junctions, which evaluates both sides. The hits of every test, row, generated input and `--jobs` worker
are added. Code that runs only to list the rows of `@parametrize` or `@case` does not count.

A failed test still counts what it ran. The report is marked incomplete, and any minimum fails,
when a test times out or crashes, or when `--fail-fast` stops the run. A report is written only
over a report of the same format, and HTML only into a new or empty folder or one that
`sigil test` wrote. Symbolic links are refused. With `--format=json` the console report goes to
standard error.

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
archive stored elsewhere.

The checks need the C driver's sanitizer libraries. Fedora provides them in `libasan` and `libubsan`. On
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
sigil test tests/ --profile=ci --jobs 4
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
assertion failed: assert divide(6, 3) == 3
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

`sigil test tests/ --jobs 4` runs up to four tests at the same time, and
`--jobs 0` one for each CPU. The default is 1. The report keeps the order of
the declarations, so a test is printed after those before it. Tests that run
together must not share a file, a port or another outside resource. With
`--fail-fast` nothing more starts after a failure, and the tests that are
already running finish and are reported. `--jobs` cannot be combined with
`--no-capture`.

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

Designed in: [SEP-037: Built-in Test Runner](../../proposals/037-test-runner.md), [SEP-054: Property-Based Testing](../../proposals/054-property-based-testing.md), [SEP-092: Weak References](../../proposals/092-weak-references.md), [SEP-122: A Unified Test API](../../proposals/122-unified-test-api.md).
