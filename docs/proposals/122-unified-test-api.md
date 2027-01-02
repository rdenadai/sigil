---
sep: 122
status: implemented
proposed: 2026-12-29
approved: 2026-12-29
implemented: 2027-01-01
superseded-by:
categories: [testing, verification, toolchain]
depends-on: [028, 037, 054, 123]
related: [013, 014, 022, 024, 025, 039, 041, 047, 055, 110]
---

# A Unified Test API

> **Status:** implemented. Accepted on 2026-12-29. The compiler written in Sigil has
> [test dependencies](#test-dependencies), the
> [assertion statement](#assertions-and-diagnostics),
> [rows and generated inputs](#tables-and-generated-inputs),
> [parallel runs](#parallel-runs), [settings](#project-settings-and-profiles),
> [shared fixtures](#shared-fixtures-and-generators) and
> [coverage](#code-coverage). The Python reference compiler does not.

**Guide:** [Assertions](../lang/02-intermediate/09-testing.md#assertions), [rows and explicit cases](../lang/02-intermediate/09-testing.md#rows-and-explicit-cases), [coverage](../lang/02-intermediate/09-testing.md#coverage) and [injection in tests](../lang/02-intermediate/12-injection.md#tests). **Example:** [`20c-table-tests.sl`](../examples/02-intermediate/20c-table-tests.sl) and [`20d-coverage.sl`](../examples/02-intermediate/20d-coverage.sl).

## Motivation

A developer who fixes a bug should be able to keep the smallest failing
input, add a few named boundary cases and check the same behavior over
generated values. Today Sigil generates and shrinks inputs, but sharing
setup and reporting each hand-picked case separately takes manual work.
Changing a comparison into a more informative failure also requires a
different assertion spelling. A passing suite can still miss an entire
error path. Source coverage should show that gap in the same test run.

Keep one `test` declaration and one assertion statement. A reader should
be able to tell where every input comes from by reading the test header
and its attributes. The design draws on pytest fixtures, parametrization
and assertion reporting, and on Hypothesis strategies and explicit examples.

## Complete examples

### One assertion

```sigil
fn divide(a: int32, b: int32) -> Result[int32, string]:
    if b == 0:
        return Err('zero divisor')
    return Ok(a // b)

test 'integer division':
    assert divide(10, 2) matches Ok(5)
    assert divide(10, 0) matches Err(_)
    assert 10 // 2 == 5, 'integer quotient'
```

The test passes. Change `Ok(5)` to `Ok(6)` and the runner reports the
source location, expression, actual value `Ok(5)` and pattern `Ok(6)`.

### Shared setup, named cases and a property

Save this example as `cart_test.sl`.

```sigil
from std.language.testing import Draw

fn total(cart: list[int32]) -> int64:
    let amount: int64 = 0
    for item in cart:
        amount += int64(item)
    return amount

fn cart() -> list[int32]:
    let items: list[int32] = []
    return items

fn price() -> int32 & {Draw}:
    return perform Draw.int32(0, 10000)

fn cart_cases() -> map[string, tuple[int32, int32, int64]]:
    return {
        'two prices': (120, 80, 200),
        'free item': (0, 80, 80),
        'refund': (120, -20, 100),
    }

@inject(cart)
@parametrize(cart_cases())
test 'cart total'(cart: list[int32], a: int32, b: int32, expected: int64):
    cart.append(a)
    cart.append(b)
    assert total(cart) == expected

@inject(cart)
@given(amount=price())
@case({'free': 0, 'upper bound': 10000})
test 'adding an item'(cart: list[int32], amount: int32):
    let before = total(cart)
    cart.append(amount)
    assert total(cart) == before + int64(amount)
```

With a clean replay cache, `sigil test cart_test.sl --seed 42` reports
four passing results. Three are named rows. The fourth is a property with
two explicit examples and 100 generated cases. The runner creates 105
independent carts. Changing the refund expectation to 99 fails only
`cart total[refund]`. Rerun it with `sigil test cart_test.sl --filter refund`.

### Explicit generators with @given

Use bare `@given` to make type-directed generation visible. Omit it for
the same behavior. Use named bindings to supply custom generators.

```sigil
from std.language.testing import Draw

fn die() -> int32 & {Draw}:
    return perform Draw.int32(1, 6)

@given
test 'widening preserves order'(a: int32, b: int32):
    assert (a < b) == (int64(a) < int64(b))

@given(first=die(), second=die())
@case([(1, 1), (1, 6), (6, 6)])
test 'sum of two dice'(first: int32, second: int32):
    assert 2 <= first + second <= 12
```

The dice property runs the three explicit pairs first. Each generated trial then
calls `die()` separately for each argument. The equivalent existing header
is `test 'sum of two dice'(first: int32 from die(), second: int32 from die()):`.
The attribute changes where the generator is written, preserving the
generation and shrinking rules of SEP-054.

### A collection of explicit cases

```sigil
fn boundaries() -> list[int32]:
    return [-1, 0, 1]

@given
@case(boundaries())
test 'integer roundtrip'(value: int32):
    assert int32(string(value)) == value

@given
@case([[], [1], [1, 1], [1, 2, 3]])
test 'copy preserves length'(items: list[int32]):
    let other: list[int32] = []
    for item in items:
        other.append(item)
    assert other.len() == items.len()
```

Each property produces one result. The first runs three explicit cases
and the second runs four, followed by the usual generated trials. The
outer list supplies cases. Use `@case([42])` for one integer and
`@case([[42]])` for one list containing that integer.

### A property per row

```sigil
@parametrize(divisor={'two': 2, 'ten': 10})
@given
@case([-1, 0, 1])
test 'floor division reconstructs the input'(divisor: int32, n: int32):
    let q = n // divisor
    let r = n % divisor
    assert int64(q) * int64(divisor) + int64(r) == int64(n)
```

Each row fixes the divisor and tries three explicit numerators before
100 generated numerators. A passing default run gives two results from
206 invocations with a clean replay cache. Widening the
arithmetic keeps the intermediate product representable for negative inputs.
A failure shrinks only `n`. The divisor and row label remain fixed.

## Interfaces

Extend [sigil.ebnf](../../src/parser/sigil.ebnf) with these top-level
alternatives. Retain ordinary test declarations and typed parameters,
including `from`. The assertion production replaces the old one.

```ebnf
attributed_test = test_attribute, { test_attribute }, test_declaration;
test_attribute = injection_attribute | parametrize_attribute | given_attribute | case_attribute;
given_attribute = "@", "given", [ lparen, generator_binding,
                  { comma, generator_binding }, rparen ], newline;
generator_binding = identifier, equal, expression;
parametrize_attribute = "@", "parametrize", lparen,
                  [ identifier, equal ], expression, rparen, newline;
case_attribute = "@", "case", lparen, expression, rparen, newline;
assert_statement = "assert", expression, [ "matches", pattern ],
                   [ comma, string_literal ];
```

These compiler attributes add no global keyword. `matches` is contextual.
On a test, allow one each of `@inject`, `@parametrize` and `@given` in
any order. Concatenate repeated `@case` sources in declaration order.
Reuse the `injection_attribute` production and function rules from
[SEP-123](123-dependency-injection-and-managed-resources.md). Only the test
target is added here. Never execute attribute expressions during analysis
or at module initialization.

## Assertions and diagnostics

- `assert condition` requires a Boolean. `assert actual matches pattern`
  reuses the existing pattern checker, including wildcards, enums and
  records. Pattern bindings do not escape the assertion. It takes no guard and
  its pattern cannot perform an effect. `matches` is not reserved elsewhere.
- An assertion is a statement. It can also be the arm of a statement `match`,
  as in `Ok(x) => assert x == 6`. It is not the value of a `match` expression
  or the body of a lambda.
- An optional plain string literal supplies context on failure. An
  interpolated template is an error, so that a message never runs code. Keep
  the original assertion text and location even when a message is present.
- Evaluate each expression once in ordinary order. Preserve short circuiting,
  comparison chains, literal typing and overload selection. Never evaluate a
  skipped branch, rerun a call or move a value solely to print a diagnostic.
- For comparisons show both evaluated operands. For a pattern show the
  subject and source pattern. For lists and strings also show the first
  differing index and a bounded excerpt when available. Use the existing
  safe value renderer, falling back to the type for opaque values. Format
  details only on failure. Apply the same rules in optimized builds.
- A comparison chain reports the first pair that fails and does not evaluate
  the operands after it. A condition joined by `and`, `or` or `not` reports no
  operands.
- A value is cut after 200 characters. A first difference is shown for a
  failed `==` between two strings or two lists, with at most 40 characters of
  each side. String indices count characters.

For the deliberately incorrect refund row, a report includes

```text
FAIL cart total[refund]
assert total(cart) == expected
  left:  100
  right: 99
  inputs: a=120, b=-20, expected=99
```

The compiler may share comparison instrumentation with ordinary programs.
Keep existing abort behavior outside the runner. `ensures` remains a
postcondition on function returns under [SEP-047](047-design-by-contract.md).
An assertion observes the state at its own source line. Keep ordinary
assertions visible to [SEP-055](055-static-verification.md). Report unsupported
proof obligations honestly and execute runtime checks as usual.

## Test dependencies

Use [SEP-123](123-dependency-injection-and-managed-resources.md) providers
as fixtures. A regular function supplies a value. A managed provider
declares `Resource[T]` or `Resource[T, E]`. Only `@inject` requests a
dependency. Each target must be a typed test parameter. Bare names bind
by name and `@inject(cart=basket)` selects a different provider explicitly.
The provider is resolved outside the test parameter scope. Exclude
injected parameters from property generation and E0396. A test with
only injected parameters runs once. Fixture dependencies use the same
attribute on provider functions. No separate fixture marker is needed.

```sigil
fn base() -> int32:
    return 10

@inject(base)
fn doubled(base: int32) -> int32:
    return base * 2

@inject(base, doubled)
test 'shared dependency'(doubled: int32, base: int32):
    assert doubled == 2 * base

test 'ordinary property'(base: int32):
    assert int64(base) * 2 == int64(base) + int64(base)
```

The first test constructs `base` once. The second still generates 100
integers by default. A consumer of `doubled` alone need not request `base`.
Apply the graph checks and loan rules of SEP-123. Start a fresh scope for
each selected invocation, including every explicit case, generated trial,
solver candidate, replay and shrink attempt. Share a node only within
that scope. Injection cannot reset global state. A provider must create
fresh mutable state if the test requires isolation. Injection and cleanup
cannot draw from the property stream.

### Setup and teardown

```sigil
fn basket() -> Resource[list[int32]]:
    let items: list[int32] = []
    print('open')
    yield items
    print('close')

@inject(cart=basket)
test 'fresh basket'(cart: list[int32]):
    assert cart.len() == 0
```

With capture disabled this prints `open` then `close`. The runtime enters
the managed scope after generating inputs, records the result only after
cleanup, and drops all cached values before the next trial. An ordinary
`Iterator[T]` provider supplies the cursor. Only the managed signature
creates an acquisition and release pair.

A test has no user-visible `Result` return. Its runner handles each
reachable resource error directly. Report setup and release failures with
provider name, type and phase. Skip the body on acquisition failure.
Preserve the primary failure, attach secondary failures in unwind order
and continue cleanup. A fixture failure stops the property and disables
shrinking and saving. A failed assertion in the body remains eligible for
shrinking when cleanup succeeds.

Use the executor if the body or any provider requires async execution.
Reject a blocking provider in such a graph. In synchronous tests both
resource phases may block. Join or cancel and drain test-owned tasks before
release. A forced stop can interrupt cleanup and must be reported.

A failed assertion cancels the Tasks of the test and runs them to their end
before the releases, in every async test, with or without `@inject`. Then the
`finally` blocks around the failure run, innermost first, with the releases of
what was entered inside them, in synchronous tests too. The Task that failed
then ends as a cancelled one for those that wait for it, which unwind. A jump
cannot leave a fiber: the `finally` blocks around the reader of a generator that
fails do not run. A second failure while
they end is secondary and does not cancel again. Tasks that cannot end are a
secondary cleanup failure, and the deadline of the runner covers a cleanup
that hangs.

Implement recoverable assertion propagation through helpers and awaited
tasks before enabling managed test dependencies. Record phase, failure
kind and location independently of stderr and SIGABRT. Keep the production
abort path and ordinary generator restrictions unchanged.

## Tables and generated inputs

Resolve a named `@given(x=expr)` as if `x: T from expr` appeared in the
test header. Use the same expression scope, expected type, effect checks
and draw stream. Generate in header order regardless of binding order.
Only the property runner evaluates these expressions, once per parameter
per generated trial or replay attempt. Fixture setup happens later.
Evaluate each `@parametrize` and `@case` source during discovery, and again
in each process that runs a row or a case. The run fails when the items
differ between two evaluations.

Reject `@given()`, positional arguments, unknown or repeated names, and
a second explicit source for the same parameter. A test can use `from`
and named `@given` for different parameters. Bare `@given` selects no
specific parameter. Require at least one generated parameter after all
bindings are resolved whenever either form of `@given` is present.

1. Resolve fixture requests, `from` and named `@given` bindings first.
   `@parametrize(source)` binds all remaining header parameters in
   declaration order. `@parametrize(divisor=source)` binds only `divisor`.
   Reject an empty target set, an unknown target or any overlap with
   fixtures or generators. A single target receives the whole item,
   including a record or tuple. Multiple targets require a tuple of the
   same arity with compatible field types.
2. Both attributes, `@parametrize` and `@case`, share one source reader.
   Each source may be a literal, a module value or a call such as
   `cart_cases()`. Accept `list[T]`, `array[T, N]` and `map[string, T]`.
   `Iterator[T]` is a source too, with the cursor rules below. Sequence and cursor labels are zero-based decimal indices.
   Map keys label rows in ascending UTF-8 byte order. Reject empty labels,
   brackets and line breaks. For example, `@parametrize([0, 1, 2])`
   supplies three cases for a single integer parameter.
   Require deterministic sources independent of fixtures and Draw. Follow
   [SEP-028](028-iterator-values-and-consumption.md) when consuming a cursor.
   Accept `Ok(Some(item))`, stop only at `Ok(None)` and fail discovery on
   `Err` even after valid rows. Require a fresh cursor per evaluation.
   Reject module cursors and factories returning shared cursors: a cursor
   that something else still holds, also under a lazy pipeline, fails the run. Release
   discovery's reference on every recoverable exit under SEP-028.
   Before running any row reject empty or failed sources, more than 10,000
   rows or 10,000 explicit cases per test, or over 64 MiB of encoded inputs
   per test. Stop on the first excess. Apply a separate discovery deadline.
   Freeze scalars, strings, tuples, records, enums, Option, Result, unions,
   arrays, lists and maps recursively by value. Reject resource handles,
   classes, nested cursors, cycles and repeated mutable references within
   one item. Rebuild fresh values per invocation. Use a versioned typed
   encoding with lengths, variant tags, exact scalar bits, declaration
   field order and map insertion order for replay fingerprints and
   reconstruction. Sort only the outer map labels. Inner map order is
   observable under [SEP-009](009-collections.md).
3. Unbound parameters and those with `from` or named `@given` form a property. Keep
   [SEP-054](054-property-based-testing.md) generation, refinement checking,
   shrinking, saved failures and solver integration. A fully bound row
   runs once regardless of `--cases`. A fixture-only test runs once.
4. `@case(source)` supplies concrete values for all generated parameters
   in header order, excluding fixtures and fixed table columns. Apply the
   same single-item and tuple rules as for table rows. Reject a scalar
   source, a bare tuple, named arguments, a wrong tuple arity and any
   `@case` without generated parameters. Require type and refinement
   compatibility, even when the generator would never draw that value.
   Run every explicit case once per selected row with fresh fixtures.
   Preserve duplicate inputs. Explicit cases take no random draws, do
   not consume `--cases` and never shrink. On failure identify the row,
   the one-based source ordinal and the map key or zero-based item index.
5. After explicit examples, follow SEP-054 for replay, solver candidates
   and generation. Each row gets its own budget. Generate or restore values
   before fixture setup. Keep the row and fixtures out of the shrink trace.
   Only accept a smaller candidate that reproduces the same failure site
   and category. A passing isolated rerun is flaky under the existing rules.

### Identity, filtering and replay

Discover a separate result named `test name[row label]` for each row.
Reject collisions with other discovered names in that module. An explicit case
is a trial within a result. Filtering selects rows, never individual
explicit cases. Filter expanded names before constructing any
fixtures. Preserve existing capture, fail-fast and sanitizer options.
Fail-fast waits for current cleanup. With `--cases 5`, the division
example runs six explicit and ten generated trials. Adding `--filter ten`
selects three explicit and five generated trials.

Key saved failures by the existing property identity plus row label and
a fingerprint of the typed row values. Invalidate incompatible entries
after edits. Keep existing identities and draw sequences for unlabelled
properties. Derive each labelled row's stream from the run seed and its
stable identity, independent of filtering, order and worker scheduling.
Print a shell-quoted command with file, profile, expanded filter, seed
and effective case budget. For saved failures omit the seed and restore
replay. For solver inputs include `--verify` and bind fixed row values.
Never synthesize fixture inputs. Skip unsupported solver queries with a
reason and still run the tests. Preserve `sigilc.tests/1` and JSON-only
stdout. Use one result per expanded name, including phase and case details
in failure text and the existing property report for generated trials.

## Parallel runs

`sigil test --jobs N` runs up to N test cases at the same time, across files.
The default is 1 and `--jobs 0` means one job for each CPU. Results are reported
in the order of the declarations. Saved failures of a file are written by one
case at a time. With `--fail-fast` nothing new starts after a failure and the
running cases finish. `--jobs` other than 1 cannot be combined with
`--no-capture`.

## Project settings and profiles

Read the nearest trusted `sigil.toml` for the test target under
[SEP-039](039-package-manager.md). Standalone files retain CLI options
and defaults. No `@settings` attribute or settings import is needed.

```toml
[package]
name = "shop"

[test]
config = "tests/settings.toml"
fail_fast = false
capture = true
timeout = 10000

[test.property]
cases = 100
max_shrinks = 1000
replay = true

[test.coverage]
enabled = true
branch = true
source = ["src"]
exclude = ["tests", "generated"]
fail_under = 85
branch_fail_under = 75
reports = ["term-missing", "html"]

[test.profile.dev.property]
cases = 20

[test.profile.ci.property]
cases = 1000
max_shrinks = 2000

[test.profile.ci.coverage]
fail_under = 90

[test.profile.stress.property]
cases = 100000
max_shrinks = 5000
```

Optional `tests/settings.toml` uses the test table contents directly.
Allow one trusted local file relative to the manifest. Reject nested includes.

```toml
[property]
cases = 500

[profile.ci.property]
cases = 5000
```

Resolve keys from highest to lowest priority. Explicit CLI arguments win,
then the selected profile, local test settings, external base settings and
runner defaults. Local keys override external keys within the same profile.
Merge tables by key, replace lists and preserve explicit false and zero.
Profiles cannot choose another file or profile. Without `--profile`, use
base settings. These invocations assume both files above.

```sh
sigil test tests                            # 100 cases per property
sigil test tests --profile dev              # 20
sigil test tests --profile ci               # 1000 and 90% line minimum
sigil test tests --profile ci --cases 50000 # 50000 and 90% line minimum
sigil test tests --profile stress           # 100000
```

Reject unknown keys, profiles, unreadable files and invalid values before
discovery. Locate the offending file and key. Keep the CLI ranges and
defaults for cases and shrink attempts. Accept unsigned 64-bit seeds
(decimal strings above TOML's signed range). Fixed seeds disable saved
replay. `--random-seed` clears an inherited seed. `--replay` or `--no-replay`
overrides the default of replaying without a fixed seed. Reject explicit
`--seed` with `--replay`. JSON forces capture over TOML. Keep the error
for explicit `--no-capture --format=json`. Reject opposing CLI flags.

Use monotonic deadlines. Default to 60 s for discovery per declaration, shared by all its sources,
60 s for an ordinary test or property loop, 10 s per property trial and
60 s total for shrinking. A positive `timeout` in ms replaces the individual
invocation limit from generation through cleanup, including explicit,
replay, solver and shrink trials. Keep outer budgets and shorter shrink
limits. The earliest deadline wins. A discovery timeout fails discovery.
Only a timeout in the property body can be a shrinkable counterexample.
Before retrying, shrinking or saving any failed trial, require confirmation
that cleanup succeeded or that no managed acquisition was attempted.
Record the start of acquisition before entering the first provider and
acknowledge completion after the last release via the runner status channel.
Treat lost or ambiguous status after forced termination as incomplete cleanup.
Stop the property, preserve the original failure and report the interrupted
phase. Never retry that trial automatically.

A property loop gets its 60 s budget per selected row. Start discovery before the first source call and
include source exhaustion. Start the separate shrink budget at the first
shrink attempt. Never extend an outer deadline to finish cleanup.

Configured coverage paths use the project root. Exclude listed paths
and descendants. Bare `html`, `json` and `lcov` reports use `build/coverage/`,
`build/coverage.json` and `build/coverage.info`. `--no-cov` disables inherited
instrumentation, reports and gates. Reject it with explicit coverage options.

## Shared fixtures and generators

Search beside each test through its trusted project root, or only beside
a standalone file. Never search siblings or follow symlink escapes. Resolve
local names first, then the nearest matching shared declaration. Bind each
provider's dependencies relative to its definition. Follow the cycle and
size checks of [SEP-013](013-modules.md). Require `export` for shared value
providers, managed providers and generators. Private helpers remain local.
Only attributes on tests and test generator expressions see this implicit
namespace. Providers resolve their own dependencies by ordinary lexical
lookup and explicit imports. Production functions never search conftest.

Resolve that namespace in the editor, `--check`, normal builds and test
builds without running initializers, setup or generators during analysis.
Only test binaries link shared code, once per module. Exclude conftest
files from coverage. Reject executable top-level statements in these files.

For the cart example, move `cart`, the Draw import and `price` into
`tests/conftest.sl`. Declare both `export fn cart() -> list[int32]` and
`export fn price() -> int32 & {Draw}`.
The test file keeps `total`, `cart_cases`, `@inject(cart)` and
`@given(amount=price())`.

## Code coverage

Coverage is an opt-in part of `sigil test`. It measures execution of Sigil
source. A hit says that a line ran. It cannot tell whether a test checked
the correct result.

### Command line

```sh
sigil test tests --cov
sigil test tests --cov=src --cov-branch --cov-report=term-missing
sigil test tests --cov=src --cov-report=html:build/coverage
sigil test tests --cov=src --cov-branch --cov-fail-under=90 --cov-branch-fail-under=80 --cov-report=lcov:build/coverage.info
sigil test tests --cov=src --format=json --cov-report=json:build/coverage.json
```

- `--cov` enables line coverage for project modules in the test build.
  `--cov=PATH` selects a Sigil file or source tree relative to the working
  directory. Repeat explicit paths to take their union. Enumerate all
  eligible source files in these paths, including modules never imported
  by the tests. Analyze unlinked files for the inventory without running
  initializers. Diagnose missing paths and analysis errors.
- `--cov-branch` additionally measures source decision outcomes.
- `--cov-report` is repeatable. The default `term` shows per-file counts
  and totals. `term-missing` adds missing line ranges and outcome labels.
  `html:DIR` writes a local annotated source report with an index.
  `lcov:FILE` and `json:FILE` write machine-readable reports. Explicit
  formats replace the default. Reject duplicate destinations.
- `--cov-fail-under=P` sets the global line minimum. The independent
  `--cov-branch-fail-under=P` requires `--cov-branch`. Both accept decimal
  percentages from 0 through 100 inclusive. No default minimum. Coverage
  modifiers require enabled coverage via configuration or `--cov`.

### Worked example

Save this program as `price.sl`. Only the first condition outcome is
covered by the test.

```sigil
fn price_after_discount(price: int32, free: bool) -> int32:
    if free:
        return 0
    return price

test 'free item':
    assert price_after_discount(80, true) == 0
```

Run `sigil test price.sl --cov --cov-branch --cov-report=term-missing`.
The native compiler prints this report.

```text
File        Lines   Covered    Branches   Covered    Missing
price.sl      2/3    66.67%         1/2    50.00%    4, 2:false
TOTAL         2/3    66.67%         1/2    50.00%
```

Adding `assert price_after_discount(80, false) == 80` to the test covers
line 4 and the false outcome. Both totals become 100%. With a 90% line
minimum the first run fails the gate even though its assertion passes.

### What counts

- Count the first source line of each executable statement and control
  condition once per file. A hit on any site assigned to that line covers
  it. Exclude comments, signatures, type declarations, test
  bodies, compiler-generated code, the runtime and external dependencies.
  Exclude standalone `*_test.sl` files by default. Production functions
  beside inline tests remain eligible. Project code called by fixtures,
  helpers and generators counts normally. Ordinary helpers in a production
  module count unless excluded by the rules above.
- Count both outcomes of each `if`, `else if`, loop condition and conditional
  expression, including implicit fallthrough. A condition that is written as
  the literal `true` or `false`, as in `loop true`, has one possible outcome
  and is not a decision; its line still counts. Other expressions that happen
  to be constant are counted. `and` and `or` on junctions evaluate both
  operands, so they are not short circuits and are not decisions. Count enter and exhaustion
  for iteration, each selected `match` arm, both outcomes of a guard and
  skip versus evaluate for each short-circuit operator. Count success and
  propagation of each `try` expression. Exclude synthetic LLVM branches,
  runtime checks and implicit scheduler paths. Assign distinct IDs by file,
  source span, kind and outcome before optimization or specialization.
- Discard hits from inventory, discovery and unselected tests, including the
  evaluation of a row or case source in the process that uses it. Start
  recording when a selected invocation begins, including generation and
  cleanup. Merge across binaries, imports, generic specializations,
  async tasks, fixture phases, named rows, examples, generated inputs,
  executed solver cases, replays and shrink attempts. A solver proof alone
  adds no hits. Repeated calls never inflate coverage. Keep the denominator
  fixed when filtering the same build. Display the filter and seed so a
  property run can be repeated. Do not merge data from previous runs.
- Compute totals from summed covered and eligible counts. Compare exact
  ratios before rounding for display. Show an empty metric as `N/A` and
  fail a requested threshold for that metric. No selected tests cannot
  satisfy a gate. A filtered run reports only the selected execution.
  A failed test remains a failure regardless of coverage.

### Reports and failure handling

Keep `--format=json` stdout compatible with `sigilc.tests/1`. Send console
coverage to stderr in this mode. The separate `sigilc.coverage/1` JSON
artifact contains the run scope, filter, seed, completeness, sorted
project-relative files, executable and hit line numbers, decision spans
and outcomes, totals and threshold results. Use one-based source locations.
LCOV uses one source record per file and stable branch IDs. HTML escapes
source text and file names. Reports contain no operand values.

A missed minimum or failed report write returns a nonzero exit status.
On fail-fast truncation, crash, timeout or lost worker data, preserve
available hits, mark the report incomplete and fail requested gates. A failed
assertion or contract is an ordinary failure, not a crash.
Do not emit a successful empty report on compile failure. Write each file to
a temporary file beside it and rename it into place after aggregation. Reject
stale or mismatched source maps. Keep test failures visible even if report
generation also fails. Check destinations before any test runs. Reject
overlapping targets and symbolic links, and replace a file only when it is a
report of the same format. Write HTML only into a new or empty folder or one
that `sigil test` wrote. Never clear an existing directory. A change of the
destination by another process during the write is not defended against.

## Error handling

Report declaration errors during `--check`, including unused injection bindings.
Point to the conflicting declaration or cell and identify the parameter.
For example, a named binding that also requests the same fixture gives

```text
@inject(base)
@parametrize(base=[1, 2])
test 'ambiguous'(base: int32):
    assert base > 0

error: parameter 'base' has two sources, @inject and @parametrize
```

Emit setup, assertion, generation and teardown failures as distinct phases.
Keep compile errors separate from executed failures. Either fails the run.
For a dependency cycle, show the path, for example `client -> db -> client`.

## Migration

The public testing guide uses only `assert`.

| Removed builtin | Replacement |
| --- | --- |
| `assert_eq(a, b)` | `assert a == b` |
| `assert_ne(a, b)` | `assert a != b` |
| `assert_matches(x, Ok(_))` | `assert x matches Ok(_)` |

The native compiler removed the three builtins in the change that shipped the
assertion statement, after the repository's own code, examples and proposals
were migrated. There is no warning period and no source fix, because the
language has no users outside the repository. The names are free for a program
to declare. Parenthesize operands as needed: `await` and `try` take everything
after them. A plain `assert x == None` narrows `x` for the code after it.

## Implementation notes

1. Update grammar, parser, formatter, analyzer and assertion lowering.
   Preserve source spans and report values without re-evaluation. Keep
   test-only code out of normal binaries.
2. Normalize named `@given` bindings to the existing generator metadata
   before property analysis. Preserve attribute spans for diagnostics.
   Evaluate bounded case sources during discovery. Reuse one compiled test body with
   typed inputs per declaration. Add labelled examples, stable row identity
   and fixed inputs to the property runner. Preserve old tests unchanged.
3. Bind test entries to the SEP-123 planner. Validate failure propagation,
   cancellation and cleanup before enabling managed or async providers.
4. Add source site mapping and optional hit recording in Sigil codegen.
   Preserve the probes through LLVM optimization. Use process-visible
   bitmaps with race-safe updates, collected by the runner before binary
   cleanup. Merge against source identities rather than binary addresses.
   Keep instrumented artifacts separate in build caches. Disabled coverage
   emits no probes, buffers or reports. Coverage must coexist with ASan.
5. Update the guide, examples and linter. The Python reference compiler
   keeps the removed builtins and gets no new syntax.
   No Python testing library or additional native dependency is required.

## Performance and memory

For R rows, E examples and N generated trials per row, a passing property
without replay or solver inputs runs R × (E + N) bodies. A fully fixed
table runs R bodies. Setup cost per invocation is linear in the reachable
fixture graph. Release fixture state before the next invocation. Besides
the stored rows, retain the current trial and normal replay and shrink state.

Benchmark 1, 100 and 1,000 rows against hand-written cases and the existing
property runner with a fixed seed. Record compiler time, IR size, process
count, peak RSS and elapsed time for normal and optimized builds. Report
toolchain, platform, median and spread over ten runs. Check that the body
appears once per specialization, passing assertions perform no diagnostic
formatting and live fixture counts return to zero between trials.

Measure line and branch instrumentation separately against coverage off.
Track runtime, binary size and peak memory for 1 and 10,000 property trials.
Hit storage should scale with sites and concurrent workers, independently
of the number of completed trials.

### Measured

Measured on 2027-01-01 with the compiler written in Sigil, LLVM 21 and GCC 15.2,
on Linux 7.0 x86-64, an Intel Core i7-8750H with 12 threads, while other work ran
on the machine. Each value is the median of ten runs, with the fastest and the
slowest in brackets.

Coverage was measured by running the test binary of one property by itself, so
the times leave out the compiler. The peak memory is the resident set of that
process.

| Coverage | Binary | 1 trial | 10,000 trials | Peak RSS at 10,000 |
| --- | --- | --- | --- | --- |
| off | 76,616 B | 3.1 ms [3.0, 3.3] | 22.7 ms [22.2, 23.8] | 1,798 KiB |
| line | 76,880 B | 2.6 ms [2.5, 2.8] | 21.1 ms [20.0, 22.6] | 1,768 KiB |
| line and branch | 76,880 B | 2.8 ms [2.6, 3.0] | 20.4 ms [19.5, 21.3] | 1,828 KiB |

The probes add 264 bytes here. Their cost in time is inside the noise, and the
memory does not grow with the number of trials.

Rows were compared with the same checks written as one test each, and with one
property of as many cases. `Build` is the time until the first test process, and
`all` is the whole command. The peak memory is that of the largest process, which
is the compiler. The IR is the same body for every number of rows.

| Checks | Form | Build, debug | All, debug | All, `--optimize` | IR, debug | Processes | Peak RSS |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | rows | 0.23 s | 0.27 s [0.19, 1.13] | 0.21 s [0.20, 0.26] | 150 KB | 2 | 89 MiB |
| 1 | tests | 0.08 s | 0.08 s [0.07, 0.10] | 0.07 s [0.06, 0.10] | 32 KB | 1 | 84 MiB |
| 1 | property | 0.08 s | 0.08 s [0.08, 0.31] | 0.08 s [0.07, 0.13] | 35 KB | 1 | 84 MiB |
| 100 | rows | 0.18 s | 0.40 s [0.38, 0.59] | 0.43 s [0.40, 0.57] | 150 KB | 101 | 89 MiB |
| 100 | tests | 0.22 s | 0.42 s [0.36, 0.56] | 0.35 s [0.32, 0.40] | 162 KB | 100 | 86 MiB |
| 100 | property | 0.09 s | 0.09 s [0.09, 0.11] | 0.09 s [0.08, 0.10] | 35 KB | 1 | 84 MiB |
| 1,000 | rows | 0.23 s | 3.8 s [3.3, 12.5] | 3.7 s [3.0, 11.1] | 150 KB | 1,001 | 89 MiB |
| 1,000 | tests | 2.7 s | 7.3 s [4.0, 25.4] | 7.2 s [3.7, 17.9] | 1,366 KB | 1,000 | 110 MiB |
| 1,000 | property | 0.08 s | 0.08 s [0.08, 0.10] | 0.09 s [0.07, 0.17] | 35 KB | 1 | 84 MiB |

Each row runs in its own process, which reads the whole source again, so the run
time of a large table grows with the square of its size.

## Alternatives and decisions

Keep `ensures` for postconditions and `assert` for immediate checks.
Explicit `@inject` avoids changing properties by adding a provider.
Optional `@given` keeps existing tests valid. Use collections for `@case`
even with one input. Only `@parametrize` creates independent results.
Coverage thresholds are opt-in per metric. Keep runner policy in TOML
rather than individual test attributes. Ordinary generators retain their
effect restrictions so a lazy pipeline cannot silently block an async task.

## Validation

- Exercise all five configuration layers, missing or invalid settings,
  zero, false, list replacement, CLI overrides, JSON capture and deadlines.
  Compare editor and build resolution for nested, private and cyclic providers.
- Check scalar, tuple, record, map and iterator sources. Reject partial
  iterator failures, mutable aliases, unsafe payloads, invalid names,
  type mismatches, missing generators, wrong arity and discovery limits.
- Count 105 cart invocations and 206 division invocations. Check filtering,
  repeated sources, shared cursor rejection, independent factories and
  replay invalidation for reordered inner maps. Verify stable row seeds and unchanged
  draw sequences with `@given`, `from`, explicit cases and solver inputs.
- Test short circuits, single evaluation, pattern mismatches, shadowed
  legacy names, formatting and normal builds. Compare optimized output.
- Check shared dependencies, move errors, blocked cleanup, reverse order,
  failures in setup, helpers, awaited tasks and teardown, interrupted
  cleanup, ASan, fail-fast and shrink identity without SIGABRT. Confirm
  ordinary generators still reject blocking operations. Kill a worker in
  the body and during release. Verify that missing cleanup confirmation
  blocks retries, shrinking and persistence.
- Verify exact discount coverage and exclusion of discovery hits. Compare
  text, HTML, JSON and LCOV for guarded arms, short circuits, propagation,
  unlinked modules, generics, tasks and parallel workers. Test thresholds,
  empty scopes, missing workers, stale maps, symbolic links, protected files
  and ordinary builds without probes.

## Not included

Session or module fixtures, autouse, fixture
plugins, state-machine testing, generalized assumptions, snapshot storage,
coverage-guided input generation and framework-specific decorators are outside this design.

## Delivery and references

Injection depends on [SEP-123](123-dependency-injection-and-managed-resources.md).
Assertions, property inputs and coverage can ship independently.
Extend [SEP-037](037-test-runner.md) and [SEP-054](054-property-based-testing.md).
Keep general cleanup in [SEP-024](024-regions.md) separate. A future
[SEP-110](110-test-snapshots.md) check can use
`assert testing.golden(path, text) matches Ok(_)`. Publish each stage's
availability separately and mark the full contract implemented only after
the migration, failure handling, coverage and runner checks pass.

## Revision history

### Update — 2026-12-29

- Added optional line and branch coverage, source reports and independent
  CI thresholds so users can see which paths their tests exercise. Existing
  test commands keep their behavior when coverage is disabled.
- Adopted `@fixture` and explicit `@usefixture` for tests and dependent
  providers. Replaced inline tables and examples with `@parametrize`
  and `@example`. Existing property parameters keep their meaning.
- Added optional `@given` for type-directed properties and named generator
  bindings. Both forms preserve SEP-054 behavior and explicit fixture selection.
- Renamed `@example` to `@case` and adopted the collection format of
  `@parametrize`. A property keeps one result per row and its full
  generation budget regardless of how many explicit cases it runs.
- Adopted project settings, profiles, an optional external file, shared
  `conftest.sl` and explicit CLI precedence for consistent test runs.
- Resolved the review decisions on assertion migration, runner-managed
  fixture cleanup, shared exports and JSON capture. Specified iterator
  failures, replay, timeouts, coverage boundaries and report protection.
- Replaced the provisional fixture attributes with SEP-123 injection.
  Shared providers use explicit exports. Managed and async lifetimes,
  error propagation and cancellation now have one contract for programs
  and tests. Ordinary generators retain SEP-041 semantics.
- Require confirmed cleanup before replaying a failed managed trial.
  Keep fresh discovery cursors and preserve observable map order in replay.
  Require safe publication of coverage artifacts under concurrent changes.
- Accepted the design. [#771](https://git.rdenadai.dev/rdenadai/sigil/issues/771) tracks implementation.

### Update — 2026-12-31

- Delivered with [SEP-123](123-dependency-injection-and-managed-resources.md)
  in the native compiler: `@inject` on tests, setup and teardown, provider
  failures with name, type and phase, recovery of a failed assertion through
  helpers and awaited Tasks, and the failure record of the runner. Status
  changed from `accepted` to `partial`. After a failed assertion the Tasks of
  the test are not resumed; they are not joined.
- Pending: `matches` and the other assertion forms and diagnostics,
  `@parametrize`, `@given`, `@case`, project settings and profiles,
  `conftest.sl` with shared providers and generators, and coverage. Until then
  these attributes are compile errors, and a provider that is only in
  `conftest.sl` is unknown.

### Update — 2027-01-01

- Shipped the assertion statement in the native compiler: `matches`, the
  optional message, the failure reports and assertions as arms of a statement
  `match`. Added the rules for chains, caps and interpolated messages.
- Removed `assert_eq`, `assert_ne` and `assert_matches` without the warning
  period and the source fix that the migration section required, because nobody
  uses Sigil yet. Compatibility: a call of one of them no longer compiles.
- A failed assertion now cancels the other Tasks of the test and runs them to
  their end before the releases, in every async test
  ([#843](https://git.rdenadai.dev/rdenadai/sigil/issues/843)). Before, they
  were stopped where they were and their cleanups never ran. Compatibility: a
  failed test can now run `finally` blocks and releases that it skipped.
- Added `sigil test --jobs N` to the native compiler and to this contract, so
  that slow suites can use more than one CPU. The default stays sequential.
- Added rows and explicit cases (`@parametrize`, `@case`, named `@given`),
  shared `conftest.sl` files and project settings with profiles to the native
  compiler. `[test.coverage]` is an error until coverage exists.
- A source is now evaluated during discovery and again in each process that
  runs a row or a case, and the run fails when the items changed. Rebuilding
  values in the process that uses them needs no transfer of typed values
  between processes. Compatibility: a source that is not deterministic fails.
- Deferred `Iterator[T]` sources. Lists, arrays, maps and literals are accepted.
- Implemented the versioned typed encoding (version 1) for row fingerprints
  and for the check between two evaluations: values are told apart by type,
  not by printed text. A failed input is shown as Sigil source. Classes,
  handles, cursors, tasks and one mutable container twice in an item are
  errors. Sets are accepted, in insertion order. Each invocation gets a fresh
  copy of the frozen item, which the test can change like a generated value.
  `complex` cannot be in a row because collections cannot hold it yet.
- `--verify` asks the solver once for each row, with its fixed whole numbers,
  booleans, bytes and characters bound, and never gives a value to a fixture.
  Other rows, and tests with generators of their own, run and report why they
  were not asked.
- The discovery deadline is one for all the sources of a test. In the process
  that runs a row or a case, fixtures are built before the sources are
  evaluated again.
- Tests with rows or explicit cases can be `async` or use `await`.
- Fixed `--verify` on a test with `@inject`: the solver read the wrapper that
  builds the fixtures, found nothing and said nothing. It now reads the body,
  chooses only the generated parameters, and every test that it cannot ask
  says why on stderr, with or without fixtures.
- Shipped coverage in the native compiler: line and branch, the five report
  formats, both minimums and `[test.coverage]` with profiles. `--no-cov` turns
  the settings off.
- Simplified how reports are written. Directory handles, immutable versions and
  the atomic switch were dropped in favour of a temporary file and a rename,
  refusing links and foreign files, because a report is a local build output
  and the extra machinery was out of proportion. A concurrent change of the
  destination is no longer defended against.
- Settled details found in implementation: a failed assertion or contract does
  not make a report incomplete; sources of rows and cases are not recorded when
  a process evaluates them again; `else if` replaces `elif` in the text.
- Conditions written as the literal `true` or `false` are no longer branch
  decisions, because one outcome could never happen and held coverage below
  100%. `and` and `or` on junctions are not listed either, for the same reason.
- A failed assertion now runs the `finally` blocks of the failing Task and of
  those that wait for it, and those of a synchronous test
  ([#857](https://git.rdenadai.dev/rdenadai/sigil/issues/857)). Before, they
  never ran. Compatibility: a failed test can run code that it skipped.
- Added `Iterator[T]` sources of `@parametrize` and `@case`, the last deferred
  item. A cursor is read up to the first item over a limit, and one that
  something else holds fails the run.
- The command that reproduces a failed property now has `--cases` whenever the
  run did not use 100 cases, and `--verify` for a counterexample of the solver.
  Before, a profile with fewer cases could give a command that did not reach the
  failing case.
- Recorded the row and coverage measurements, also the one of 10,000 trials.
- Checked the contract against the code and added tests for the validation items
  that had none. Status changed from `partial` to `implemented`.
