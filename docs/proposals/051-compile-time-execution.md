---
sep: 051
status: accepted
proposed: 2026-12-19
approved: 2026-12-23
implemented:
superseded-by:
---

# Compile-Time Execution

> **Status:** accepted. The design is approved; nothing is implemented yet.
> Builds on [SEP-046](046-pure-functions.md).

## Motivation

Some values are known before the program runs but are tedious or
error-prone to write by hand: lookup tables, array sizes derived from other
constants, precomputed CRC or sine tables, parsed configuration embedded in
the binary. Today the compiler computes only what its constant folder
understands: literals, integer expressions, and bindings with a known value,
as used for array lengths ([SEP-009](009-collections.md)). Anything that
needs a function call is computed at run time, and cannot be an array
length.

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

`comptime` is already a reserved lexer keyword with no grammar production
(the parser rejects it today). This SEP gives it one:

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
- not read a module `let` binding whose value is not known at compile time;
- only call Sigil functions with bodies, or `std` natives marked
  compile-time safe (for example most of `std.math`,
  [SEP-042](042-standard-library-modules.md)).

Arguments may be literals, other `comptime` results, `const` bindings with
known values, and generic type arguments.

### What a result can be

v1 restricts results to values the compiler can embed as constants:

- scalars (`bool`, `byte`, `char`, integers, floats);
- `string`;
- `array[T, N]` of the above, and nested arrays.

The function may use lists, maps, classes, and any other value internally;
only the result is restricted. Records, tuples, and lists as results are an
open question.

### Where results are used

A `comptime` value is a compile-time constant. It can be an array length,
an argument to another `comptime` call, a literal adopted by a refinement
type ([SEP-048](048-refinement-types.md)), or an ordinary value embedded in
the program's read-only data.

### Failure and limits

A trap, failed `assert`, or contract violation during evaluation is a
compile error at the `comptime` expression, with the evaluation's message
and the call chain.

Evaluation runs with fixed limits, each a compile error when exceeded:

| Limit | Default |
|---|---|
| wall-clock time per module | 10 s |
| memory | 256 MiB |
| native stack (recursion depth) | 8 MiB |

The limits are enforced by running the evaluation in a separate process
(see below), not by counting instructions in the evaluator.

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
  limits of the child process still apply as a safety net.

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
error: array length 'SIZE' is not known at compile time
  --> table.sl:4:24
help: 'square' is pure and its argument is known; write 'comptime square(8)'
```

**Elsewhere**, a lint rule ([SEP-036](036-linter.md)) reports the candidates
that are worth a change:

| Code | Name | Default | Autofix |
|---|---|---|---|
| `L0401` | `comptime-candidate` | warning | yes |

```text
warning[L0401]: this call can run at compile time
  --> table.sl:1:14
help: write 'comptime square(8)'
```

It reports a call that qualifies for automatic evaluation in two places: the
initializer of a module `const`, and the body of a loop. Other places give
little and would only add noise. The autofix inserts `comptime`. As for every
rule, `sigil.toml` or a comment can turn it off.

The rule says "can", not "will": the evaluation may still trap or exceed a
limit, which `comptime` then reports as an error.

### Implementation: JIT through llvmlite

The recommended implementation reuses the existing pipeline:

1. The analyzer collects every `comptime` expression of a module in
   dependency order (a `comptime` that needs another's result as an array
   length waits for it).
2. Codegen emits a small LLVM module with one function per expression,
   plus the functions they call, exactly as for a normal build.
3. A child process loads the module through llvmlite's MCJIT execution
   engine (already part of the `llvmlite` dependency), links the prebuilt C
   runtime, runs each function, and writes the results back as data.
4. The parent embeds the results as constants and continues analysis.

Because the code is the code that codegen would emit, numeric semantics
match the target: checked integer overflow, `//` and `%` rounding, float
rounding and NaN behavior, and byte traps are those of
[SEP-003](003-primitive-types.md) and [SEP-004](004-operators.md) without a
second definition.

The child process gives time, memory, and stack limits that the OS enforces,
and isolates a crash in evaluated code from the compiler. One child serves a
whole module, so the cost is one process start plus JIT time per module that
uses `comptime`, not per expression.

### Cross-compilation

The JIT runs on the host. Codegen currently always targets the host triple
(`src/codegen/base.py`), so results match the target. If a cross-compilation
option lands, the evaluator must reject or emulate target-dependent results
(pointer size, `float` behavior on targets without IEEE hardware), or the
target must define the evaluation triple. This is a constraint on that future
option, not on v1.

### `--check` and the editor

`--check` must not write files (AGENTS.md). JIT evaluation runs in memory,
but it needs the C runtime as a loadable library. If the runtime library is
not already built, `--check` skips evaluation and reports a `comptime` value
as unknown; uses that require it (an array length) are reported as "unknown
until build" rather than as errors.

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
- [SEP-042](042-standard-library-modules.md): natives marked compile-time
  safe.

Optional: [SEP-036](036-linter.md), for the lint rule, and
[SEP-055](055-static-verification.md), for proof by computation.
Termination is not required: the time limit stops a looping evaluation.

## Phasing

1. **MVP:** `comptime` on calls with scalar and string results, JIT in a
   child process, limits, diagnostics, array lengths from `comptime`, and the
   help text that suggests `comptime` where a constant is required.
2. Array results; compile-time-safe `std.math` natives; the lint rule `L0401`.
3. Automatic evaluation in optimized builds.
4. Predicate evaluation for refinement literals (SEP-048).
5. Records and tuples as results; caching of results across builds by
   function hash.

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
  v1: it needs instrumentation in emitted code. Open question.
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

- Are wall-clock limits acceptable for reproducible builds, or is
  instruction counting needed so a slow machine never fails a build that
  passes elsewhere?
- How do `--check` and the language server obtain a built runtime library
  without writing files?
- Which result types after v1: records, tuples, lists, maps?
- Should results be cached across builds, keyed by the hash of the evaluated
  functions?
- Should SEP-020 literal conversions run through `comptime` when their
  conversion is pure?

## Status

Accepted. `comptime` is a reserved lexer keyword; no compiler stage
implements it.

## See also

- [Pure Functions](046-pure-functions.md)
- [Hygienic Macros](027-macros.md)
- [Linter](036-linter.md)
- [Custom Numeric Literals](020-custom-numeric-literals.md)
- [Collections](009-collections.md)
- [Static Verification](055-static-verification.md)
- [Language reference](../lang/README.md)
- [SEP index](README.md#sep-index)
