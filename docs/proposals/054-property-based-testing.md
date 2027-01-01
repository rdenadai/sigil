---
sep: 054
status: implemented
proposed: 2026-12-19
approved: 2026-12-23
implemented: 2026-12-24
superseded-by:
categories: [testing, verification]
depends-on: [037]
related: [055, 060]
---

# Property-Based Testing

> **Status:** implemented. Tests with parameters, builtin and explicit generators,
> shrinking, reports, and saved counterexamples work on Linux. A parameter of a
> refinement type ([SEP-048](048-refinement-types.md)) gets valid values only. With
> `--verify` the counterexamples of a solver
> ([SEP-055](055-static-verification.md)) run first. Extends the test runner of
> [SEP-037](037-test-runner.md).

**Guide:** [Testing](../lang/02-intermediate/09-testing.md#property-tests), [`std.language.testing`](../lang/std/language/testing.md). **Example:** [`20b-property-tests.sl`](../examples/02-intermediate/20b-property-tests.sl).

## Motivation

An example test checks one input. A property test states a fact that must
hold for every input and lets the runner search for a counterexample:

```sigil
test 'reverse twice is the identity'(items: list[int64]):
    assert reverse(reverse(items)) == items
```

```text
sigil test tests/ --cases 10000 --seed 42
```

When a property fails, the runner shrinks the input to a small one that
still fails and prints it with the seed that reproduces it. QuickCheck
(Haskell) introduced the technique; Hypothesis (Python) refined shrinking.

Property tests matter for Sigil in two ways:

- **For users**, they test contracts and refinements
  ([SEP-047](047-design-by-contract.md), [SEP-048](048-refinement-types.md))
  on thousands of inputs before anyone tries to prove them.
- **For the compiler**, they find bugs in codegen and the runtime: a
  property such as "`to_list(iter(xs)) == xs`", "a `map` and a list of pairs
  agree", or "`--optimize` and the default build print the same thing" runs
  generated inputs through the real native pipeline, including ownership
  and reference counting in the C runtime.

The optional verification track ([SEP-055](055-static-verification.md)) is
complementary: properties find counterexamples quickly and cheaply, proof
covers every input. A counterexample reported by the solver can seed a
property test, and a property that keeps passing is a candidate for proof.

## Syntax

A test may declare parameters after its name:

```sigil
test 'sorted output is ordered'(items: list[int32]):
    items.sort()
    for i in range(1, items.len()):
        assert items.get(i - 1) <= items.get(i)

test 'parse inverts format'(n: int64, width: int32 from widths):
    assert parse(format(n, width)) == Ok(n)
```

The grammar extends SEP-037's contextual `test` declaration:

```ebnf
test_declaration = "test", string, [ lparen, [ test_parameter,
                   { comma, test_parameter } ], rparen ], colon, block;
test_parameter = identifier, colon, type, [ "from", expression ];
```

`from expr` names an explicit generator for that parameter. Without it, the
type's builtin generator is used. The expression sees the names of the module,
not the other parameters. A parameter has no default. Empty parentheses make an
ordinary test.

Runner options, accepted by `sigil test` and `sigilc --test`:

```text
--cases N        cases per property (default 100)
--seed S         64-bit seed (default: random, always printed)
--max-shrinks N  shrink attempts per failure (default 1000)
```

A test without parameters runs once, as today.

An effect operation may have the name of a builtin type, because `perform` and
handler clauses always write it after the effect: `Draw.int32`.

## Semantics

### Generators

**Builtin generators** exist for `bool`, `byte`, `char`, `int8`, `int32`,
`int64`, `float32`, `float64`, `string`, `list[T]`, `set[T]`, `map[K, V]`,
`array[T, N]`, tuples, `Option[T]`, `Result[T, E]`, and `Union[...]` of
generable members, and for a refinement of any of these (see
[Refinements](#refinements-contracts-purity)). Integer generators favor small values and the edges
(`0`, `-1`, minimum, maximum). Float generators include `0.0`, `-0.0`, and
infinities, but not NaN: it is not equal to itself, so it would break every
property that uses `==`. An explicit generator can return it. Collection sizes
grow with the case index, as in QuickCheck: case `i` has at most `i mod 100`
elements, and a collection inside another one a quarter of that. A `tuple[T, ...]`
has at least one element, because no expression makes an empty one. Strings are
mostly ASCII, with some control, combining, and wide characters. A parameter of
any other type without `from` is error `E0396`.

**Explicit generators** cover records, classes, enums
([SEP-049](049-sum-types.md)), and any type the
user wants to shape. A generator is a function that performs the `Draw`
effect, exported by a new module `std.language.testing`:

```sigil
from std.language.testing import Draw

fn points() -> Point & {Draw}:
    return Point {
        x: perform Draw.int32(-100, 100),
        y: perform Draw.int32(-100, 100),
    }

test 'distance is symmetric'(a: Point from points(), b: Point from points()):
    assert distance(a, b) == distance(b, a)
```

`Draw` is an ordinary effect ([SEP-022](022-effects.md)) with monomorphic
operations (`int32(low, high)`, `int64(low, high)`, `float64(low, high)`,
`bool()`, `size()`, `choice(n)`). Both ends of a range are included, `choice(n)`
is an index below `n`, and `size()` follows the growth above. An empty range or
choice ends the test with an error. `std.language.testing` also exports Sigil helpers
built on it: `list_of(element)`, `one_of(generators)`, and
`frequency(weights, generators)`, which take generator functions. The compiler
puts the expression after `from` in a function of its own, with a handler for
`Draw` that reads from the case's choice sequence. The file need not import
`Draw` for that. A literal takes the type of the parameter. For a parameter of type `Option[T]` or `Union[T, ...]` the generator
function must return that type; one that returns `T` is error `E0300`. No new mocking
or generator syntax is needed: this is the same mechanism SEP-037 uses for mocks.

Generators for records, classes, and enums are not derived
automatically; automatic derivation is out of scope for this SEP.

### Choice sequences and shrinking

Every draw, including draws inside builtin generators, reads the next number
of a **choice sequence**. A case is fully determined by its sequence. The
sequence for case `i` comes from a PRNG seeded with `(seed, i)`.

A choice is an unsigned 64-bit number with an upper limit, and a smaller number
means a simpler value: for an integer 0, 1, -1, 2, -2, and so on, or the same
order from the end of the range nearest to 0. A collection draws whether to go on
before each element, so removing the choices of one element leaves a valid
sequence.

Shrinking edits the sequence, not the generated value: it deletes blocks,
replaces numbers with smaller ones, alone, together with equal ones, or against a
later one that grows, and swaps numbers that are out of order. A shorter sequence
is simpler, then the one that is smaller number by number. Only a simpler one
is kept, so shrinking always ends. Each candidate is
replayed through the same generators, so a shrunk input is always one the
generators could produce. Explicit generators and refinement constraints
therefore hold for shrunk values without a hand-written shrinker. A
candidate is kept when the test still fails **with the same failure**: the
same assertion location, or the same kind of trap. The message may change,
because it contains the values. This is the approach of Hypothesis's
internal shrinking.

### Running cases

SEP-037 compiles a file into one binary and starts it once per test; a trap
or failed assertion aborts the process. Property tests keep that isolation:

1. The runner starts the binary for the property with the seed and case
   count. The binary runs cases in a loop, in process, and writes the index
   of each case to a status file before starting it. The file is separate from
   the output of the program, and survives a crash.
2. If the process exits normally and says in the file that all cases ran, every
   case passed. A case that ends the program with exit status 0 has failed.
3. If it aborts, the runner knows the failing case index. It reruns that
   case alone to record its choice sequence, then shrinks: each candidate
   sequence is one process run, until no candidate fails, or
   `--max-shrinks` or the time limit below is reached. A sequence of 65,536
   choices or more is not recorded to its end, shrunk, or saved; the report
   shows that case as it is.
4. A case that fails once and passes on replay is reported as **flaky**.

The per-test timeout of SEP-037 applies to the case loop; shrinking has its
own budget of 60 seconds. One case may take 10 seconds, so an endless loop is found
and shrunk like any other failure. During shrinking a candidate that ends in time
does not count as endless.

A case ends with its runner. A signal such as `SIGTERM` makes the runner stop the case
and remove its files, and on Linux the case also ends when the runner is killed. Only
the process that the runner started writes the status file, so a process that the test
forks cannot report a pass.

All cases of a property run in one process, so a case can see global state that an
earlier one changed. Such a failure passes on replay, and the flaky report says so.

A counterexample is saved in the build folder, beside the test binary, as its
sequence and the seed that found it. The next run without `--seed` replays it
first and forgets it once it passes. With `--seed` a run depends on the seed alone.
The old seed may give other cases after an edit of the test, so the report of a saved
case prints the command without `--seed`.

### Counterexamples of a solver

`sigil test --verify` first asks z3 ([SEP-055](055-static-verification.md)) for
arguments that make a test fail. It does so for each test that gets all its values from
the builtin generators and uses only what SEP-055 models; the others run as always. The
arguments are only candidates, because of a function with a contract the solver knows no
more than that contract. So the runner tries each one as a case, before the made-up
cases. A case that fails is shrunk, reported, and saved like any other. A case that passes
changes nothing. This finds what random values almost never hit, as in
`assert id != 987654321012345`.

### Reporting

```text
test reverse twice is the identity ... FAILED
  property failed after 37 cases, shrunk 12 times
  counterexample: items = [0, 1]
  reproduce: sigil test lists_test.sl --filter='reverse twice is the identity' --seed 42
  assertion failed: assert reverse(reverse(items)) == items
    --> lists_test.sl:2:5
```

Each argument prints as Sigil source, such as `['a\n', '']` or
`Point { x: 1, y: 0 }`. The `print` form would show an empty string as nothing and a
record not at all. The text gives the same value when it is pasted into a program: a
whole float has `.0`, an infinity is `float64('inf')`, a byte is `byte(7)`, and a number
in a `Union` names its type, as in `int32(7)`. An object of a class, a function, or a handle prints as its type
name; a `print` in the test shows more, because the report holds the output of the
shrunk case. `reproduce` adds `--cases` when the default would not reach the case.
A passing property prints `ok (100 cases)`, and the first line of a file names the
seed.

With `--format=json`, the `sigilc.tests/1` envelope (SEP-037) gains an
optional `property` object on the result of a parameterized test. An added
optional field keeps the schema id, as in SEP-034. `counterexample` is `null` for a
property that passes or is flaky. `stdout` and `stderr` hold the last 64 KB of the case
loop, or of the shrunk case:

```json
{"file": "lists_test.sl", "name": "reverse twice is the identity",
 "status": "fail", "exit": -6, "stdout": "", "stderr": "...",
 "message": "killed by signal SIGABRT",
 "property": {"seed": 42, "cases": 37, "shrinks": 12,
              "counterexample": {"items": "[0, 1]"}, "flaky": false, "saved": false,
              "solved": false}}
```

### Runtime PRNG

The runtime has a small seeded PRNG (SplitMix64 to seed and xoshiro256** to
draw) in `src/runtime/testing/choices.c`, linked only into test binaries with a
property. It uses integer arithmetic alone, so a seed gives the same cases on every
machine. It is not a general random-number API: that is `std.numbers.random`
([SEP-060](060-time-and-random.md)), which uses the same generator. A case makes a seed of
its own from `S` and its number, so `random.seeded(S)` gives other values.

### Refinements, contracts, purity

- A parameter of a refinement type ([SEP-048](048-refinement-types.md)) gets
  valid values only, also inside another type, as in `list[Port]` or
  `Option[Port]`. The compiler reads the simple limits of the condition, the
  parts joined by `and` that compare `value` or its length with a literal or
  a constant that the compiler knows ([SEP-047](047-design-by-contract.md)), or
  that have the form `value % n == r`, and the generator draws inside them.
  `1 <= value <= 65535` and `value % 2 == 0` therefore refuse nothing. Any other
  part is a filter: the generator makes another value until the condition
  holds.
- After 10,000 refused values in a row, or 5 seconds of them in one case, the
  test fails with "could not generate valid values" and the condition. Such a
  run ends at once: there is no case to make smaller or to save. An explicit
  generator fixes it. A condition that contradicts itself, as in
  `value > 5 and value < 3`, fails without an attempt.
- A smaller case whose values break a condition is no candidate, so a
  counterexample is always valid. The report shows a value as an expression
  of the refinement: a plain literal where that is enough, and
  `Pair((101, 'abc'))` for a tuple.
- A contract violation inside a property is a failure like an assertion,
  whether the test broke a `requires` or the function its `ensures`. The place of
  the clause and the side to blame decide whether two are the same failure. A test
  has no way to skip a case: a parameter of a refinement type, or a generator,
  gives only the values that a `requires` allows.
- Generators may perform `Draw` only. Other effects in a generator are
  rejected, `Blocking` too, so a case depends only on its sequence.

## Dependencies

- [SEP-037](037-test-runner.md): test declarations, runner, isolation,
  `sigilc.tests/1`. Required.
- [SEP-022](022-effects.md): the `Draw` effect and its handler.
- [SEP-042](042-standard-library-modules.md): `std.language.testing`.
- [SEP-049](049-sum-types.md): enums as generated values. Optional.
- [SEP-048](048-refinement-types.md): refinement types. Optional.

Optional: [SEP-055](055-static-verification.md); solver counterexamples can
seed cases. Property testing is complete without it.

## Phasing

1. **MVP:** parameterized tests, builtin generators for scalars, `string`,
   `list`, tuples, `Option`; `--cases`, `--seed`; choice-sequence shrinking;
   text and JSON reports; runtime PRNG.
2. `std.language.testing` with `Draw` and explicit generators; `set`, `map`,
   `Union`, `Result`.
3. Refinement-type generators; seeding from SEP-055 counterexamples.
4. A saved failure database, so a fixed counterexample is replayed first on
   the next run.

Implemented: all four phases.

This SEP can start early and in parallel with the rest of the series; it
needs no new type-system feature.

## Alternatives considered

- **Type-directed shrinking** (QuickCheck's `shrink` per type). Rejected:
  every explicit generator would need its own shrinker, and shrunk values can
  violate the generator's invariants.
- **Fork per case.** Cheaper isolation on POSIX. Rejected for v1: `fork`
  does not exist on Windows, and forking a process that runs threads (the
  SEP-040 executor) is fragile. The in-process loop plus replay covers it.
- **A `Gen` handle parameter instead of an effect.** Works, but adds a
  second mechanism next to effects, which SEP-037 already uses for mocks.
- **Derive generators for records and enums.** Out of scope; can be added
  later by its own SEP.

## Decisions

Settled when the SEP was accepted (2026-12-23):

- **The JSON schema stays `sigilc.tests/1`.** `property` is an optional field.
- **NaN is not generated by default.**
- **"Same failure"** is the assertion location or the kind of trap.
- **100 cases by default.** A time budget would make a run depend on the
  machine; `--cases` raises the number, for example in a nightly job.
- **No `assume`.** A condition on the input belongs to its type or its
  generator, where a filter that refuses too much is reported.
- **Properties are tests only.** A fact that belongs to a function is a
  contract ([SEP-047](047-design-by-contract.md)).

## Status

Implemented on Linux, 2026-12-24:

- the grammar, the generator functions (`src/parser/properties.py`), and `E0396`;
- `std.language.testing` (`src/std/language/testing.sl`);
- the case loop, the PRNG, and the builtin generators in `src/runtime/testing/`,
  driven by one constant per type that describes its values
  (`src/codegen/properties.py`);
- the runner, shrinking, and saved counterexamples in `src/properties/`;
- text and JSON reports, `--cases`, `--seed`, and `--max-shrinks`;
- values of refinement types: `src/analyzer/refinements/domain.py` reads the
  limits of a condition, and `src/runtime/testing/values.c` draws and filters;
- the arguments that a solver finds, with `--verify`: `src/verification/tests.py`
  asks for them, and `src/runtime/testing/choices.c` turns them into choices.

`tests/properties/` holds property tests of the builtin types and the standard
library, written in Sigil.

Records, classes, and enums ([SEP-049](049-sum-types.md)) have no builtin generator, as
decided above; a test names its own.

## See also

- [Built-in Test Runner](037-test-runner.md)
- [Testing guide](../lang/02-intermediate/09-testing.md)
- [Algebraic Effects](022-effects.md)
- [Refinement Types](048-refinement-types.md)
- [Static Verification](055-static-verification.md)
- [Language reference](../lang/README.md)
- [SEP index](README.md#sep-index)

## Revision history

### Update — 2026-12-28

- Connected property tests to the test runner, deterministic randomness and
  verification.

### Update — 2027-01-01

- Wrote the examples with `assert`, as
  [SEP-122](122-unified-test-api.md) removed `assert_eq` and `assert_ne`.
