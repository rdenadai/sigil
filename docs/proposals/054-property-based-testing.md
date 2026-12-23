---
sep: 054
status: accepted
proposed: 2026-12-19
approved: 2026-12-23
implemented:
superseded-by:
---

# Property-Based Testing

> **Status:** accepted. The design is approved; nothing is implemented yet.
> Extends the test runner of
> [SEP-037](037-test-runner.md).

## Motivation

An example test checks one input. A property test states a fact that must
hold for every input and lets the runner search for a counterexample:

```sigil
test 'reverse twice is the identity'(items: list[int64]):
    assert_eq(reverse(reverse(items)), items)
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
    for i in range(1, len(items)):
        assert items.get(i - 1) <= items.get(i)

test 'parse inverts format'(n: int64, width: int32 from widths):
    assert_eq(parse(format(n, width)), Ok(n))
```

The grammar extends SEP-037's contextual `test` declaration:

```ebnf
test_declaration = "test", string, [ lparen, test_parameter,
                   { comma, test_parameter }, rparen ], colon, block;
test_parameter = identifier, colon, type, [ "from", expression ];
```

`from expr` names an explicit generator for that parameter. Without it, the
type's builtin generator is used.

Runner options, accepted by `sigil test` and `sigilc --test`:

```text
--cases N        cases per property (default 100)
--seed S         64-bit seed (default: random, always printed)
--max-shrinks N  shrink attempts per failure (default 1000)
```

A test without parameters runs once, as today.

## Semantics

### Generators

**Builtin generators** exist for `bool`, `byte`, `char`, `int8`, `int32`,
`int64`, `float32`, `float64`, `string`, `list[T]`, `set[T]`, `map[K, V]`,
`array[T, N]`, tuples, `Option[T]`, `Result[T, E]`, and `Union[...]` of
generable members. Integer generators favor small values and the edges
(`0`, `-1`, minimum, maximum). Float generators include `0.0`, `-0.0`, and
infinities, but not NaN: it is not equal to itself, so it would break every
property that uses `==`. An explicit generator can return it. Collection sizes
grow with the case index, as in QuickCheck.

**Explicit generators** cover records, classes, enums
([SEP-049](049-sum-types.md)), and any type the
user wants to shape. A generator is a function that performs the `Draw`
effect, exported by a new module `std.testing`:

```sigil
from std.testing import Draw

fn points() -> Point & {Draw}:
    return Point {
        x: perform Draw.int32(-100, 100),
        y: perform Draw.int32(-100, 100),
    }

test 'distance is symmetric'(a: Point from points(), b: Point from points()):
    assert_eq(distance(a, b), distance(b, a))
```

`Draw` is an ordinary effect ([SEP-022](022-effects.md)) with monomorphic
operations (`int32(low, high)`, `int64(low, high)`, `float64(low, high)`,
`bool()`, `size()`, `choice(n)`). `std.testing` also exports Sigil helpers
built on it: `list_of`, `one_of`, `frequency`. In test mode the compiler
wraps each case in a handler for `Draw` that reads from the case's choice
sequence. No new mocking or generator syntax is needed: this is the same
mechanism SEP-037 uses for mocks.

Generators for records, classes, and enums are not derived
automatically; automatic derivation is out of scope for this SEP.

### Choice sequences and shrinking

Every draw, including draws inside builtin generators, reads the next number
of a **choice sequence**. A case is fully determined by its sequence. The
sequence for case `i` comes from a PRNG seeded with `(seed, i)`.

Shrinking edits the sequence, not the generated value: it deletes blocks,
replaces numbers with smaller ones, and sorts runs. Each candidate is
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
   of each case to the runner before starting it.
2. If the process exits normally, every case passed.
3. If it aborts, the runner knows the failing case index. It reruns that
   case alone to record its choice sequence, then shrinks: each candidate
   sequence is one process run, until no candidate fails or
   `--max-shrinks` is reached.
4. A case that fails once and passes on replay is reported as **flaky**.

The per-test timeout of SEP-037 applies to the case loop; shrinking has its
own budget.

### Reporting

```text
test reverse twice is the identity ... FAILED
  property failed after 37 cases, shrunk 12 times
  counterexample: items = [0, 1]
  reproduce: sigil test lists_test.sl --filter='reverse twice' --seed 42
  assertion failed: assert_eq(reverse(reverse(items)), items)
    --> lists_test.sl:2:5
```

Each argument prints in its `print` form. A type without a `print` form
prints its type name and the choice sequence.

With `--format=json`, the `sigilc.tests/1` envelope (SEP-037) gains an
optional `property` object on the result of a parameterized test. An added
optional field keeps the schema id, as in SEP-034:

```json
{"file": "lists_test.sl", "name": "reverse twice is the identity",
 "status": "fail", "exit": -6, "stdout": "", "stderr": "...",
 "message": "killed by signal SIGABRT",
 "property": {"seed": 42, "cases": 37, "shrinks": 12,
              "counterexample": {"items": "[0, 1]"}, "flaky": false}}
```

### Runtime PRNG

The runtime gains a small seeded PRNG (for example SplitMix64 to seed and
xoshiro256** to draw) in a C helper under `src/runtime/`, used only in test
mode. It is not a general random-number API. A future `std.random` should use
the same generator, so that a seed means one thing in Sigil.

### Refinements, contracts, purity

- A parameter of refinement type ([SEP-048](048-refinement-types.md)) is
  generated from its base and filtered by the predicate in v1. Too many
  rejections fail the test with "could not generate valid values"; an
  explicit generator fixes that. Smarter refinement generators are a later
  step.
- A contract violation inside a property is a failure like an assertion.
- Generators may perform `Draw` only. Other effects in a generator are
  rejected, so a case depends only on its sequence.

## Dependencies

- [SEP-037](037-test-runner.md): test declarations, runner, isolation,
  `sigilc.tests/1`. Required.
- [SEP-022](022-effects.md): the `Draw` effect and its handler.
- [SEP-042](042-standard-library-modules.md): `std.testing`.
- [SEP-049](049-sum-types.md): enums as generated values. Optional.
- [SEP-048](048-refinement-types.md): refinement generators. Optional, later
  step.

Optional: [SEP-055](055-static-verification.md); solver counterexamples can
seed cases. Property testing is complete without it.

## Phasing

1. **MVP:** parameterized tests, builtin generators for scalars, `string`,
   `list`, tuples, `Option`; `--cases`, `--seed`; choice-sequence shrinking;
   text and JSON reports; runtime PRNG.
2. `std.testing` with `Draw` and explicit generators; `set`, `map`,
   `Union`, `Result`.
3. Refinement-type generators; seeding from SEP-055 counterexamples.
4. A saved failure database, so a fixed counterexample is replayed first on
   the next run.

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
- **Properties are tests only.** A fact that belongs to a function is a
  contract ([SEP-047](047-design-by-contract.md)).

## Status

Accepted. No compiler stage implements parameterized tests.

## See also

- [Built-in Test Runner](037-test-runner.md)
- [Testing guide](../lang/02-intermediate/09-testing.md)
- [Algebraic Effects](022-effects.md)
- [Refinement Types](048-refinement-types.md)
- [Static Verification](055-static-verification.md)
- [Language reference](../lang/README.md)
- [SEP index](README.md#sep-index)
