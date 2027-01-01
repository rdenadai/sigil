---
sep: 051
status: implemented
proposed: 2026-12-19
approved: 2026-12-23
implemented: 2026-12-24
superseded-by:
categories: [metaprogramming, toolchain]
depends-on: [046]
related: [027, 055]
---

# Compile-Time Execution

> **Status:** implemented on Linux and macOS: `comptime`, the evaluation of known calls in
> optimized builds, the conditions of refinement types and the lint rule. Windows is left.
> Builds on [SEP-046](046-pure-functions.md).

**Guide:** [Compile-Time Values](../lang/04-expert/18-comptime.md). **Example:** [`33-comptime.sl`](../examples/04-expert/33-comptime.sl).

## Motivation

Some values are known before the program runs but are tedious or
error-prone to write by hand: lookup tables, array sizes derived from other
constants, precomputed CRC or sine tables, parsed configuration embedded in
the binary. The constant folder understands only literals, integer
expressions, and bindings with a known value, as used for array lengths
([SEP-009](009-collections.md)). Without this SEP, anything that needs a
function call is computed at run time, and cannot be an array length.

`comptime expr` asks the compiler to evaluate `expr` during compilation:

```sigil
pure fn square(x: int64) -> int64:
    return x * x

const SIZE = comptime square(8)
let values: array[int64, SIZE] = ...       # SIZE is 64 at compile time
```

The same `square` stays callable at run time. Only the call marked
`comptime` runs in the compiler.

Custom numeric literals ([SEP-020](020-custom-numeric-literals.md)) state
explicitly that their conversion "is not executed by a compile-time
evaluator"; this SEP provides that evaluator, without changing SEP-020.

## Syntax

`comptime` is a keyword with one grammar production:

```ebnf
comptime_expression = "comptime", unary_expression;
```

It binds like a prefix operator: `comptime square(8) + 1` evaluates
`square(8)` at compile time and adds `1` by the normal rules (which the
constant folder then folds). Write `comptime (square(8) + 1)` to evaluate
the whole expression.

`const` alone does not request compile-time evaluation. `const x =
square(8)` still runs at module initialization, as today, unless the optimizer
evaluates it early. See [Automatic evaluation](#automatic-evaluation).

## Semantics

### What can be evaluated

The operand of `comptime` must:

- have an empty effective effect set (SEP-046): no `print`, no global
  writes, no user effects, no `Blocking`;
- not read a module `let` binding, even one that nothing changes. "Nothing
  changes it" is a fact about the whole program, so a new line in another
  module could break the expression;
- only call Sigil functions with bodies, or natives without effects, such as
  those of `std.numbers.math` ([SEP-042](042-standard-library-modules.md)). A C
  function and async code cannot run.

Arguments may be literals, other `comptime` results, constants of any module,
and a local `const` whose initializer meets the same rules. A parameter, `self`,
a local `let`, a local function and a type parameter of the function around the
expression have no value yet.

A constant of the module can hold an object or a collection. When the program changes a part of
it, the expression cannot read it: its value would depend on the moment.

The operand has no expected type, because the value exists before the place is
analyzed. `comptime 0.1` is a `float32`, also where a `float64` is expected; the
place then widens it by the normal rules.

### What a result can be

A result is a value that a literal can write, with parts that are such values again:

| Type | In the program |
|---|---|
| `bool`, `byte`, `char`, integers, floats, `string` | a literal |
| `array[T, N]`, `list[T]`, `set[T]`, `map[K, V]` | a new collection each time the expression runs |
| `tuple[A, B]`, `tuple[T, ...]`, `Option[T]` | a literal |
| a record or an enum, generic or not | a literal with all fields |

Each other type is `E0407`: an object of a class, a protocol value, a function, an iterator, a
range, a `complex`, a matrix, a `Union` and a `Result`. An object has an identity, which a copy
would lose. A function that returns a `Result` can handle the error before it returns, or
fail an `assert`, which stops the build.

The function may use any value internally; only the result is restricted.

**A collection is new at each use.** A `comptime` expression stands for its literal, and
`[1, 2]` in a program makes a new list each time it runs. So does `comptime numbers()`: a
function that changes the list which it got does not change what the next call gets. A
`const` of the module runs its expression once, and holds that one list. The rules for a
change of a constant are those of [SEP-009](009-collections.md).

**Equal parts replace a shared part.** A value is written part by part, so two places of
the result that held one list hold two equal lists. Only a change of one of them can show
the difference.

**The parts keep what made them.** An enum keeps its variant, a map and a set keep their
order, and a float keeps every bit. The `invariant` of a record held when the function
built it, and the program does not check it again.

A result of a refinement type has its base type, and so has a part of a collection and a
type argument: a function that returns `list[Port]` gives a `list[int32]`. Where the place
has a type with refinements, each part of the value enters it as an element of the written
literal does ([SEP-048](048-refinement-types.md)): `const P: Port = comptime next(80)` and
`const OPEN: list[Port] = comptime ports()` check each value, in the compiler. A part that
breaks its condition is `E0401` at the `comptime`. The same holds for sets, maps, tuples,
arrays, options and the type arguments of records and enums. A field of a record keeps the
type of its declaration.

A value can have at most 1 MiB, and 64 values inside each other, as the nodes of a chain
that an enum builds. A part that is reached twice counts twice. A collection of scalars,
and a map from scalars to scalars, is data of the program, so a large table costs no code.
Any other literal of 64 elements or more, written or computed, keeps its constants as data
too, and one loop builds its elements in order. This needs elements of at most 32 forms:
`'a'` and `None` are two, and an element that calls a function has none.

### Where results are used

A `comptime` value is a compile-time constant. It can be an array length,
an argument to another `comptime` call, a literal adopted by a refinement
type ([SEP-048](048-refinement-types.md)), or an ordinary value embedded in
the program's read-only data. The names of a tuple pattern are constants too: after
`const (WIDTH, HEIGHT) = comptime size()`, `WIDTH` can be an array length.

### Failure and limits

A trap, failed `assert`, or contract violation ([SEP-047](047-design-by-contract.md))
during evaluation is a compile error at the `comptime` expression, with the
evaluation's message and the call chain:

```text
error[E0408]: the evaluation failed: contract violated: requires x % 2 == 0: x must be even
  --> main.sl:14:11
   |
14 | const A = comptime wrap(8)
   |           ^^^^^^^^
   = note: at main.sl:3:5, caller: main.sl:7:12, blame: caller, in 'half', called by 'wrap'
```

| Code | Meaning |
|---|---|
| `E0405` | a value that the operand needs is not known at compile time |
| `E0406` | the operand has an effect |
| `E0407` | the type of the result cannot be embedded |
| `E0408` | the evaluation failed |
| `E0409` | the evaluation exceeds a limit |

Evaluation runs with fixed limits, each a compile error when exceeded:

| Limit | Default |
|---|---|
| processor time per module | 10 s |
| memory | 256 MiB |
| native stack (recursion depth) | 8 MiB |
| size of a value | 1 MiB |
| values inside each other | 64 |

The limits are enforced by running each evaluation in a process of its own
(see below), not by counting instructions in the evaluator. Memory and stack are
limits of one expression. The time is the processor time of the evaluated code alone,
so a loaded machine, the start of the process and the code generation do not decide what
compiles. A process that does not end at all is stopped after 600 seconds. macOS does not enforce the limit of memory; the time
limit still applies there.

### Automatic evaluation

A call that could be marked `comptime` often is not. In an optimized build
(`--optimize`), the compiler looks for such calls and evaluates them itself:

```sigil
fn square(x: int64) -> int64:          # not marked pure, but it is
    return x * x

fn main() -> None:
    print(square(8))                   # an optimized build embeds 64
```

A call qualifies when all of this holds:

- The effective effect set of the function is empty. The compiler infers it
  (SEP-046), so the function needs no `pure`.
- Every argument is a known scalar or `string`. Mutable arguments do not
  qualify, because the call could change them.
- The result is a scalar or a `string`.
- The call meets the other rules of
  [What can be evaluated](#what-can-be-evaluated).

This is an optimization and nothing else. It never changes what a program
means, which programs compile, or which errors they report:

- **The value is not a compile-time constant.** `const SIZE = square(8)` is
  still not an array length. A program must not start or stop compiling
  because of an optimization; `comptime` states the requirement.
- **A failed evaluation is not an error.** On a trap, a failed `assert`, or an
  exhausted budget, the call stays in the program and runs as written. The trap
  then happens at run time, and only if the call is reached.
- **It has a small budget.** The generated code counts function entries and
  loop iterations, and stops at a fixed number per call and per module. A count
  gives the same result on every machine, so builds stay reproducible. The
  limits of the child process still apply as a safety net. The budget is 10
  million steps for a call, and 50 million steps and 256 calls for a module.

Three more rules keep the meaning of the program:

- A call of a generic function qualifies only with explicit type arguments, since
  the place of the call can decide the others.
- A stage of a pipe does not qualify, because it gets another argument.
- A `string` of more than 4096 bytes stays a call, so that a program does not grow
  by a copy at each place.

Only calls of functions are looked at, with or without the name of a module, and
not calls of methods. When a call qualifies, the calls in its arguments are a part
of it.

LLVM already folds simple arithmetic calls at `-O3`. This step adds what LLVM
gives up on: long loops, recursion, and functions that build strings, lists, or
maps on the way to a small result.

A normal build and `--check` do not look for these calls, so they keep their
speed. `--verbose` lists the calls that an optimized build evaluated.

### Suggestions to the user

The compiler and the linter tell the user where `comptime` would help. Neither
runs any code for this: they look at effects and known arguments only.

**Where a constant is required**, the error names the fix:

```text
error[E0380]: Array length must be a non-negative compile-time integer
  --> table.sl:5:13
   = help: Write `comptime square(8)` as the value of 'SIZE' to compute it at compile time
```

The effects of a function are not known yet when a type is resolved, so the help
does not promise them. `comptime` itself reports an effect.

**Elsewhere**, a lint rule ([SEP-036](036-linter.md)) reports the candidates
that are worth a change:

| Code | Name | Default | Autofix |
|---|---|---|---|
| `L0401` | `comptime-candidate` | warning | yes |

```text
warning[L0401]: this call can run at compile time
  --> table.sl:1:14
   = help: write `comptime square(...)`
```

It reports a call that qualifies for automatic evaluation in two places: the
initializer of a module `const`, and the body of a loop. Other places give
little and would only add noise. The autofix inserts `comptime`. As for every
rule, `sigil.toml` or a comment can turn it off.

The rule says "can", not "will": the evaluation may still trap or exceed a
limit, which `comptime` then reports as an error.

### Implementation: JIT through llvmlite

The implementation in `src/comptime/` reuses the pipeline, before the analysis of
the program:

1. The compiler collects every `comptime` expression in dependency order (a
   `comptime` that needs another's result waits for it).
2. It cuts a slice out of the program: the declarations that the operands reach by
   name, and one constant for each operand. The slice goes through the normal
   analysis, which finds effects and types, and the normal code generation.
3. A child process, which is a fork of the compiler, loads the code through
   llvmlite's MCJIT execution engine (already part of the `llvmlite` dependency)
   with the C runtime as a shared library. It runs each expression in a fork of
   its own, and writes the results back as data. The code counts its steps and
   notes its calls, for the budget and for the call chain.
4. The parent puts the values in the syntax tree as literals, and the analysis of
   the program starts.

An array length can depend on a value, so a value must be known before the types.
That is why the evaluation does not wait for the analysis of the program. A slice
also means that an error elsewhere in the program does not stop an evaluation.

The build folder keeps the shared library and the last 512 values in
`.sigil-comptime/`. The key of a value is a hash of the slice and of the compiler,
so a change that the expression does not reach costs nothing. The library is linked
from the objects of the C runtime that the program links too
([SEP-039](039-package-manager.md#build-cache)), with the matrix kernels only when an
evaluation uses them. An optimized build
does not keep the values of calls without `comptime`: what it evaluates must not
depend on an earlier build.

A module without `comptime` pays for one look at a flag that the parser sets.

The condition of a refinement type ([SEP-048](048-refinement-types.md)) is evaluated for
the literals that enter it, when the analyzer cannot decide it: it calls a function,
computes, or has any other part that the constant folder does not know. The conditions of a module
run together after the analysis, each
with `value` as a constant and a limit of 10,000,000 steps. `false` is `E0401`; after
`true`, the program has no check. When an evaluation fails, the check stays in the
program. `--check` does the same, see [below](#--check-and-the-editor).

Because the code is the code that codegen would emit, numeric semantics
match the target: checked integer overflow, `//` and `%` rounding, float
rounding and NaN behavior, and byte traps are those of
[SEP-003](003-primitive-types.md) and [SEP-004](004-operators.md) without a
second definition.

The child process gives time, memory, and stack limits that the OS enforces,
and isolates a crash in evaluated code from the compiler. One child serves the
expressions of a module that can run together, so the cost is about one fork
plus JIT time per module that uses `comptime`, not per expression.

### Cross-compilation

The JIT runs on the host. Codegen currently always targets the host triple
(`src/codegen/base.py`), so results match the target. If a cross-compilation
option lands, the evaluator must reject or emulate target-dependent results
(pointer size, `float` behavior on targets without IEEE hardware), or the
target must define the evaluation triple. This is a constraint on that future
option, not on v1.

### `--check` and the editor

`--check` runs on each keystroke, and must not write files (AGENTS.md). It
evaluates, because a wrong length or a failed `assert` is worth a report, with
three rules:

- It reads the shared library and the values that a build left in the build
  folder, and writes nothing. A known value needs no child process.
- Without the library, it does not evaluate. The condition of a refinement type is the
  exception: `sigil` has its evaluator built in, so a check without a build runs it, and a
  constant that breaks it is `E0401`, as in a build.
- All evaluations of one check have 2 seconds together, by the clock. More is no
  error: the values are unknown.

A changed literal of a type such as `Uuid`, whose condition calls a function, costs a check about
140 ms on a machine where the whole check takes 530 ms: 85 ms to analyze and compile the condition,
40 ms to run it, and the rest to find the library and the known values. The machine code of these
conditions is made without optimization. That code needs more stack, but a condition that cannot be
evaluated is no error, so a check never reports more than a build. A cache outside of the project
would save the 85 ms, and is not worth its key and its limit of size.

A value that a check cannot get is unknown, and an unknown value is no error: the check
accepts it wherever some value of its type is valid. An unknown array length equals every
other length. An unknown integer fits an `int8`, an unknown value satisfies the condition of
a refinement type, and an unknown divisor or step is not zero. Its type is known, so a
`string` in the place of a `Port` is still an error. A build always evaluates, so it
reports what a check could not.

A build follows the same rule for the value of an expression that failed, so it reports
that failure and not what follows from it.

### Proof by computation

A pure function that terminates ([SEP-055](055-static-verification.md)
`decreases`) and is evaluated by `comptime` on closed arguments establishes a
fact by running it, the way Lean's `decide` and `#eval` check closed
propositions by computation. `const CHECKED = comptime check_primes()`,
where `check_primes` asserts `is_prime(65537)`, fails the build if the fact is
false. SEP-055 may accept such closed facts as proven without asking the
solver.

### Relation to macros

[SEP-027](027-macros.md) reserves hygienic macros, which transform syntax
before analysis. `comptime` runs analyzed, typed code and produces values,
not syntax. They overlap if macros may call `comptime` functions to decide
what to expand. v1 keeps them separate: `comptime` cannot produce syntax or
types, and reflection over types is out of scope.

## Dependencies

- [SEP-046](046-pure-functions.md): the empty effect set of evaluated code.
  Required.
- [SEP-009](009-collections.md) and [SEP-002](002-variables.md): known
  values and array lengths, which `comptime` results extend.
- [SEP-042](042-standard-library-modules.md): natives without effects.

Optional: [SEP-036](036-linter.md), for the lint rule, and
[SEP-055](055-static-verification.md), for proof by computation.
Termination is not required: the time limit stops a looping evaluation.

## Phasing

1. **MVP:** `comptime` on calls with scalar and string results, JIT in a
   child process, limits, diagnostics, array lengths from `comptime`, and the
   help text that suggests `comptime` where a constant is required. Done.
2. Array results; `std.numbers.math` natives; the lint rule `L0401`. Done.
3. Automatic evaluation in optimized builds. Done.
4. Predicate evaluation for refinement literals (SEP-048). Done.
5. Records, enums, tuples, `Option` and collections as results; results are kept across
   builds. Done.

## Alternatives considered

- **An AST or IR interpreter in Python.** No JIT and no runtime library
  needed, and `--check` works everywhere. Rejected as the main path: it
  re-implements every operator, overflow check, float rule, string and
  collection operation of the runtime, and the two definitions would drift.
  A mismatch silently changes the meaning of a program between `comptime`
  and run time.
- **JIT in the compiler process.** Faster to start. Rejected: a crash or
  runaway allocation in evaluated code would kill the compiler or the
  editor's language server, and no OS limit applies.
- **Instruction counting instead of a timeout.** Deterministic. Rejected for
  the limits of `comptime`: a limit in steps says nothing to the user, and an
  explicit request may take its time. Automatic evaluation counts, because there
  the machine must not decide what the program contains.
- **Evaluate during the analysis of the program**, where an expression stands.
  Rejected: a type can need the value before the function that computes it is
  analyzed, and the analysis rewrites the tree that code generation reads.
- **One frozen collection for all uses of a `comptime` list.** No copy at each use.
  Rejected: the type `list[T]` promises methods that change it, so a change would trap
  far from the `comptime`. The [persistent collections](053-persistent-collections.md)
  are for values that are shared.
- **Make every `const` compile-time.** Rejected: it changes when existing
  initializers run and which programs compile.
- **Let an automatically evaluated value be a constant**, usable as an array
  length. Rejected: whether a program compiles would depend on the optimizer
  and its budget, and a change inside a function could break a distant
  declaration.
- **Automatic evaluation in every build.** Rejected: it adds a child process
  and JIT time to each build during development, for speed that matters in the
  final one.

## Open questions

- Should a `comptime` in a generic function run once for each type argument? It
  cannot name a type parameter now.
- Should SEP-020 literal conversions run through `comptime` when their
  conversion is pure?

## Status

Implemented (2026-12-24): the explicit `comptime` with every result type above, its
limits, the automatic evaluation in optimized builds, the conditions of refinement types,
the suggestions and the behavior of `--check`.

Left: systems without `fork`. On Windows, `comptime` is the error `E0405`, and an
optimized build evaluates no call.

## See also

- [Pure Functions](046-pure-functions.md)
- [Hygienic Macros](027-macros.md)
- [Linter](036-linter.md)
- [Custom Numeric Literals](020-custom-numeric-literals.md)
- [Collections](009-collections.md)
- [Static Verification](055-static-verification.md)
- [Language reference](../lang/README.md)
- [SEP index](README.md#sep-index)

## Revision history

### Update — 2026-12-28

- Recorded purity as a prerequisite for compile-time evaluation and linked macros and
  static verification.

### Update — 2026-12-31

- A check of the native compiler now evaluates the condition of a refinement type without
  a build, so it reports the `E0401` that a build reports (#788). It writes nothing, and the
  time budget of a check still applies.
