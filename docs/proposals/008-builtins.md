---
sep: 008
status: implemented
proposed: 2026-09-14
approved: 2026-09-14
implemented: 2026-09-23
superseded-by:
categories: [fundamentals]
depends-on: [003]
related: [007, 058, 080]
---
# Built-in Functions

> **Status:** implemented.
> `input`, `len`, `abs`, `min`, `max`, the full cast surface (`int8/32/64`,
> `float32/64`, `byte`, `bool`, `string`), `assert`, and the `range()` builtin.
> The `for` loop is fully lowered for ranges, lists, sets, and strings.
> Complex arithmetic (`+`, `-`, `*`, `/`, `==`, `!=`) is implemented. `print(complex)`
> formats as `real+imagi`. `print` and `len` work inside generic functions
> after specialization, and `min` and `max` with a bound such as
> `T: Comparable`; `abs` needs a concrete numeric type.
> The [collection built-ins](#reductions), `print` of several values, the prompt
> of `input`, `len` of a range or matrix and the checked casts of the
> [2027-01-01 update](#update--2027-01-01) are in the compiler written in Sigil
> only; the Python reference does not have them.

**Guide:** [Built-in Functions](../lang/01-basics/08-builtins.md), [Cast Expressions](../lang/01-basics/09-casts.md). **Example:** [`08-builtins-and-casts.sl`](../examples/01-basics/08-builtins-and-casts.sl), [`08b-collection-builtins.sl`](../examples/01-basics/08b-collection-builtins.sl).

A small set of functions live in every Sigil program's prelude. They have no
declaration site and no import; they resolve through the analyzer's builtin
table and lower to runtime calls or LLVM intrinsics during code generation.

## Reference

Builtins take their arguments by position. A named argument, as in
`min(a=1, b=2)`, is error `E0306`.

A builtin is not a value, since its code depends on the types of its
arguments. Its name anywhere except as the callee of a call or as a pipe stage
is error `E0371`. A lambda that calls it is a value.

| Builtin | Signature | Notes |
|---|---|---|
| `print(value, ...)` | `(T, ...) -> None` | Takes one or more values; none is `E0306`. Evaluates all of them from left to right, then writes their texts, separated by one space, and a newline to stdout. Dispatches per type: `i32`, `i64`, `f32`, `f64`, `bool`, `string`, `char`, `byte` (printed as i32), `complex` (formatted as `real+imagi`), collections, records, classes, unions, `Option`, and `Result` at any depth ([SEP-058](058-core-protocols.md#what-each-type-has)). Floats use the float text rule below. |
| `input()`, `input(prompt)` | `(string) -> string` | Writes the prompt without a newline and flushes stdout, then reads one UTF-8 line. Malformed subsequences become `U+FFFD`; line terminators are stripped and embedded NUL is preserved. EOF returns the empty string. |
| `len(value)` | `(sized value) -> int64` | Unicode scalar-value count for strings; element count for arrays, `list`, `set`, `map`, and tuples; item count for a range; number of rows for a `Matrix`; byte count for a `std.files.io` `Buffer`; for a class or protocol value, the result of its method `len(self) -> int64`. Any other argument is rejected with `E0307`. Before issue #171 the result was `int32`; that is a breaking change. |
| `hash(value)` | `(T) -> int64` | The number that sets and maps use to find `value`; equal values have equal hashes. A class gives it with `hash(self) -> int64` ([SEP-058](058-core-protocols.md)). A value that cannot be a map key is rejected with `E0305`. |
| `reversed(value)` | `(T) -> Iterator[U]` | Reads a list, array, variadic tuple, string, or range from its end, without a copy. `Deque`, `SortedSet` and `SortedMap` give theirs through the method below; `PriorityQueue` and `LruCache` have none, since a heap has no reverse order without a copy and the cache is not indexed by age. A class gives it with `reversed(self) -> Iterator[U]` ([SEP-058](058-core-protocols.md#iteration)). Any other argument is rejected with `E0307`. |
| `abs(value)` | `(numeric) -> numeric` | Returns a `byte` unchanged. Signed integers use `llvm.abs.iN` and trap on the minimum value; floats use `llvm.fabs.fN`. Preserves the argument type. |
| `sum(source)` | `source -> T` | See [Reductions](#reductions). |
| `min(source)`, `max(source)` | `source -> Option[T]` | See [Reductions](#reductions). |
| `some(source[, p])`, `every(source[, p])` | `(source, T -> bool) -> bool` | See [Reductions](#reductions). |
| `min(a, b)` | `(T, T) -> T` | Uses unsigned ordering for `byte`, signed ordering for other integers, `llvm.minnum` for floats, and the order of scalar values for `char` and `string` ([SEP-005](005-strings.md)). Tuples and classes use `compare` ([SEP-058](058-core-protocols.md#order)); the first value wins a tie. A number literal takes the type of the other value ([SEP-003](003-primitive-types.md)). |
| `max(a, b)` | `(T, T) -> T` | Uses unsigned ordering for `byte`, signed ordering for other integers, `llvm.maxnum` for floats, and the order of scalar values for `char` and `string`. Tuples and classes as for `min`. |
| `range(stop)` | `() -> range[int32]` or `range[int64]` | Builds `range {start=0, stop, step=1}`. Arguments are `byte`, `int8`, `int32` or `int64`; `byte` and `int8` widen to `int32`. If any is `int64` the range is `range[int64]` and the others, literals included, widen (issue #171, so `range(len(values))` works). |
| `range(start, stop)` | same | Builds `range {start, stop, step=1}`. |
| `range(start, stop, step)` | same | Builds `range {start, stop, step}`. Step can be negative for descending iteration. |

The following iterator and lazy pipeline builtins are implemented by SEP 028
and SEP 029, using the Result contract from SEP 018:

| Builtin | Signature | Notes |
|---|---|---|
| `iter(source)` | `source -> Iterator[T]` | Creates a lazy single-pass cursor. An object gives the one of its method `iter`; an iterator gives itself. |
| `next(iterator)` | `Iterator[T] -> Result[Option[T], PipelineError]` | Consumes one value; accepts only an Iterator. |
| `transform(source, f)` | `(source, T -> U) -> Iterator[U]` | Lazy element transformation. |
| `filter(source, p)` | `(source, T -> bool) -> Iterator[T]` | Lazy selection. |
| `skip(source, n)` | `(source, integer) -> Iterator[T]` | Skips values; negative counts fail on first pull. |
| `take(source, n)` | `(source, integer) -> Iterator[T]` | Stops after `n` values; `take(0)` performs no pull. |
| `to_list(source)` | `Iterator[T] -> Result[list[T], PipelineError]` | Explicit materialization. |
| `reduce(source, seed, f)` | `(Iterator[T], A, (A, T) -> A) -> Result[A, PipelineError]` | Left fold. |
| `each(source, f)` | `(Iterator[T], T -> None) -> Result[None, PipelineError]` | Terminal side effects. |

### Reductions

`sum`, `min`, `max` (with one argument), `some` and `every` read a source: a
list, array, set, `tuple[T, ...]`, range, iterator, or a class or protocol value
with `iter`. A matrix is rejected (`E0307`, the help names its methods), and so
are maps and fixed tuples. `source |> sum` is the same call.

- The result is the value for a list, array, set, variadic tuple or range. For an
  iterator or an `iter` method, which can fail, it is
  `Result[value, PipelineError]`.
- `sum` takes `byte` and numbers; `byte` items give `int32`. An empty source
  gives zero. It adds from the left as `+`: checked integer overflow stops the
  program.
- `min` and `max` need the order of the two-argument forms and give `Option[T]`,
  `None` for an empty source; the first of equal items wins.
- `some` and `every` take `bool` items, or a predicate `T -> bool` for any item.
  The predicate performs no effects. An empty source gives `false` and `true`.
- Evaluation order: the source, then the predicate, then the items from the first.
  `some` and `every` stop at the deciding item and leave the rest of an iterator.
  The work is done at the call; none of them is lazy.
- Errors: `E0306` for a wrong number of arguments or a named argument, `E0307`
  for a source or item type that is not accepted, `E0372` for type arguments.
  A change of a list or set during the reduction stops the program, or gives
  `source_mutated` in a `Result`.
- A user function or imported name `sum`, `some` or `every` replaces the
  built-in, so earlier programs keep their meaning.

The matrix methods `sum`, `min`, `max`, `any` and `all` work along an axis and
stay separate ([SEP-059](059-numeric-matrices.md)). `any(...)` and `all(...)`
are [junction](../lang/03-advanced/04-junctions.md) constructors over the written
values, not reductions, and are unchanged.

`to_list`, `iter` and the other iterator built-ins reject a matrix with `E0307`
and name `to_flat_list()` and `to_rows()` (issue #870).

SEP-023 adds two global builtins:
`spawn(task: Task[T]) -> Task[T]` schedules the Task and returns the same
handle; it is valid only inside `async fn`. `cancel(task: Task[T]) -> None` is
idempotent and valid anywhere. They are callable names, not new lexer
keywords. Asynchronous file, stdin, timer, DNS, and TCP calls are instead
members of the explicitly imported `std.files.io` and `std.network.net` modules of
SEP-040. Existing `input()` is synchronous and is rejected inside `async fn`,
including through helpers and effect-bearing callable values: the analyzer
infers the compiler-owned `Blocking` effect described by SEP-022. `print()`
remains synchronous and may block; it is not tracked as `Blocking`.

## Casts

Casts use the parser's `type(value)` syntax. They are not builtins; the
parser produces a `CAST_EXPRESSION` node that the codegen lowers via
`src/codegen/casts.py`. Every numeric, boolean, and string conversion
the codegen supports is a valid cast.

| Source → Target | Lowering |
|---|---|
| int N -> int M | `sext` when widening, `zext` from `byte`; narrowing checks that the value fits, then `trunc` |
| int N -> float M | `sitofp`; `byte` uses unsigned `uitofp` |
| float -> int | `fptosi`; `byte` uses checked `fptoui` |
| float N → float M | `fptrunc` / `fpext` |
| string → int / float / bool | runtime parse via `sigil_parse_*_value`; aborts on invalid input |
| int / float / bool → string | runtime format via `sigil_format_*` |
| int / float → bool | compare to zero (`icmp` / `fcmp one`); NaN is false |
| string → string | identity (no runtime call) |
| any other value with a text → string | the text that `print` writes, collected by `src/runtime/text.c` |
| char → int32 / int64 / byte | the code point; `byte` traps above `255` |
| int8 / byte / int32 / int64 → char | the character of the code point; traps for a value that is no Unicode scalar value |
| bool → int8 / int32 / int64 / byte / float | `1` or `0` |
| string → complex | runtime parse of the text that `print` writes, `real+imagi` or `real-imagi`; aborts on other text |
| complex(real) | construct with imaginary component `0.0`; stored as struct {double, double} |
| complex(real, imag) | construct from two real numeric components; stored as struct {double, double} |
| complex(real=..., imag=...) | construct named components in either order; missing component is `0.0` |
| complex + / - / * / / | extracted from struct, computed field-by-field; division traps on zero denominator |
| complex == / != | both fields compared via fcmp |

| Byte operators | Result |
|---|---|
| `+`, `-`, `*`, `//`, `%`, `&`, `|`, `^`, `<<`, `>>`, `**` | `int32` or `int64` after numeric promotion |
| `/` with byte and integer operands | `float32` or `float64` after numeric promotion |

These binary byte operators promote operands to at least `int32`. Shifts
and compound assignments follow [SEP-004](004-operators.md). Integer `**`
uses checked exponentiation and traps for negative exponents or overflow.

### Float text

`print`, `string(value)`, string interpolation, collection printing, and
junction printing turn a float into text with one runtime helper,
`sigil_float_text` in `src/runtime/cast.c`. The text is the shortest
decimal that reads back to the same value, the rule of Python's `repr`. A
`float32` is read back as a `float32`, so `float32(0.1)` is `0.1`, not the 17
digits of its `float64` widening. The layout follows C's
`%g` with a precision of at least 6: no decimal point for a whole number
(`1`, `100000`, `1234567`), fixed notation from `0.0001`, and exponent
notation such as `1e+06`, `1e-05`, and `1e+300` otherwise. Infinities are
`inf` and `-inf`, NaN is `nan`, and negative zero is `-0`. The decimal point
is always `.`, whatever the C locale is. A `complex` joins its two parts as
`real+imagi` or `real-imagi`, each part with the same rule.

The digits come from the Schubfach algorithm, in `src/runtime/float_digits.c`:
three multiplications by a 128-bit power of ten tell which decimals read back
to the value, for a `float32` within the wider interval of its own neighbors.
When several shortest decimals read back, the one nearest to the value is
taken, and between two equally near ones the even one. Below a power of two the
values are twice as close, so the shortest decimal is not always the nearest
with its number of digits (`2^-24` is `5.960464477539063e-08`). The powers of
ten are built from a table of 24 entries.

An earlier version searched for the digits with `snprintf` and `strtod`, which
made float printing about 6 times as slow as the old six-digit `%g`. That
accepted cost is gone, and no text changed. Printing two million `float64`
values of 16 or 17 digits, measured in one session on a busy machine, took
9.6 s with the search, 1.7 s with `%g`, and takes 0.9 s now (0.4 s for as many
`int64` values).

Reading text as a float gives the nearest value of the target type, subnormals
included; `float32(text)` does not round to `float64` first. A text whose value
is too large for the type, or whose non-zero digits round to zero, is invalid
input. `.` is the decimal point here too, whatever the C locale is.

`int(x)` and `float(x)` are type aliases for `int32(x)` and `float32(x)`
(respectively) and go through the same path. Invalid casts are rejected
at the analyzer level; invalid input is rejected at runtime via `abort` or an
LLVM trap. `byte(x)` traps outside `0..255`.

A narrowing whose value does not fit is a runtime error with the position:
`the value does not fit int8` or `int32`. A `comptime` value reports
`integer overflow` at compile time; other constants trap when the program
runs, as `byte(-1)` does. With `--verify`, each narrowing is a condition that
the solver must prove.

`int32` to `float32` and `int64` to `float64` stay implicit and can round: these
floats hold integers exactly up to 2^24 and 2^53. `complex.parse(text)` gives a
`Result`, as `parse` of the other primitive types
([SEP-058](058-core-protocols.md)). A matrix is converted with
[`convert[T]()`](059-numeric-matrices.md), not with a cast.

## Statements

### `assert <bool-expression>`

Conditional abort. If the condition is true, control flows to the next
statement. If false, prints `assertion failed:`, the assertion's source
text, and its location to stderr, then aborts. The report of a comparison and
`assert value matches pattern` are in [SEP-122](122-unified-test-api.md#assertions-and-diagnostics).

```sigil
fn main() -> None:
    let n: int32 = 5
    assert(n > 0)
    print(n)
```

### `for <iter> in <iterable>`

Loops over a range, collection, or string. Step direction for
`..` and `..=` is inferred from the bounds (`start <= stop` means
ascending). `range(stop)`, `range(start, stop)`, and
`range(start, stop, step)` cover the function form.

```sigil
fn main() -> None:
    for i in 0..3:
        print(i)
    for i in 3..0:           # descending: 3, 2, 1
        print(i)
    for i in range(5):
        print(i)
    for i in range(10, 0, 0 - 2):  # descending by 2
        print(i)
    for x in [10, 20, 30]:
        print(x)
    for i, x in [10, 20, 30]:    # index + value
        print(x)
    for c in 'abc':               # characters: a, b, c
        print(c)
```

## Examples

```sigil
fn main() -> None:
    # print covers every primitive the compiler knows about
    print(42)            # 42
    print('hello')       # hello
    print(true)          # true
    print(3.14)          # 3.14
    print(byte(65))      # 65

    # complex arithmetic
    let a: complex = complex(2.0, 3.0)
    let b: complex = complex(1.0, 4.0)
    print(a + b)         # 3+7i
    print(a * b)         # -10+11i

    # input reads one line from stdin
    print('name?')
    let name: string = input()
    print(name)

    # the typical 'read a number from stdin' pattern
    let raw: string = input()
    let n: int32 = int32(raw)
    print(n)

    # abs preserves the argument type
    print(abs(7))        # 7
    print(abs(2.5))      # 2.5

    # min and max pick from two same-typed values
    print(min(3, 7))     # 3
    print(max(3, 7))     # 7

    # len works on strings, collections, tuples, and classes with a len method
    print(len('hello'))                          # 5
    let xs: list[int32] = [1, 2, 3, 4, 5]
    print(len(xs))                               # 5
    let m: map[string, int32] = {'a': 1, 'b': 2}
    print(len(m))                                # 2

    # casts across types
    print(string(42))                            # 42
    print(string(true))                          # true
    print(int32('7'))                            # 7
    print(bool(0))                               # false
    print(int64(42))                             # 42

    # assert aborts when the condition is false
    let x: int32 = 5
    assert(x > 0)
```

## Open items

- `reversed` does not read `PriorityQueue` or `LruCache`.
- `abs(x)` and `range(x)` do not accept a value whose type is a type parameter
  (`E0307`), and `min` and `max` accept one only with a bound that has an order. `print(value)` and `len(values)` in a generic
  function work.
- A class is a source of `iter` and `for` when it has `iter(self) -> Iterator[T]`
  ([SEP-058](058-core-protocols.md#iteration)). A generator
  ([SEP-041](041-generators-and-yield.md)) gives an `Iterator[T]` from code.
- Accepted, not implemented: with [SEP-095](095-complex-numbers-as-elements.md), `abs` of a `complex` gives a `float64`, and a
  `complex` division by zero no longer ends the program. Today `abs` preserves the argument type.
- `assert <condition>, <message>` — a custom message form is not yet
  parsed; the runtime reports the assertion's source text instead.
- Range struct is opaque and codegen-defined; programs cannot
  construct or pattern-match ranges directly.

## See also

- [Functions](007-functions.md) for user-defined functions and lambdas.
- [Primitive types](003-primitive-types.md) for the numeric types these
  builtins operate on.
- [Strings](005-strings.md) for how strings are stored and passed.
- [Collections](009-collections.md) for the
  collection methods (`append`, `len`, `get`) that live on the
  collection values rather than as standalone builtins.

## Revision history

### Update — 2026-12-28

- Recorded the primitive types used by built-ins and linked the core protocol
  definitions.

### Update — 2026-12-30

- Corrected the iteration rule for classes to match SEP-058.
- Linked the accepted `abs` and division changes of SEP-095.

### Update — 2027-01-01

- [SEP-122](122-unified-test-api.md) replaces `assert_eq`, `assert_ne` and
  `assert_matches` with forms of `assert`.
- Added the [collection built-ins](#reductions) `sum`, one-argument `min` and
  `max`, `some` and `every`. `any` and `all` stay junction constructors. The
  names do not replace a user function or import of the same name.
- `print` takes several values and `input` a prompt; with one value or none,
  they behave as before.
- `len` accepts a range and a matrix (its rows), `range` accepts `byte` and
  `int8`, `reversed` accepts `Deque`, `SortedSet` and `SortedMap`, and the
  collections of `std.data.collections` show their elements when printed.
- A matrix given to an iterator built-in or a list spread is a diagnostic with a
  code and position instead of an internal error (issue #870).
- Incompatible change: integer narrowing out of range (`int8(300)`,
  `int32(wide)`) is a runtime error instead of wrapping. To wrap, reduce the
  value first, for example `int8(((x & 255) ^ 128) - 128)`. The casts in the
  standard library, examples, tools, tests and compiler were audited and none
  relied on wrapping.
- Added numbers from `bool`, `char` from an integer or `byte`, `complex` from a
  text and `complex.parse`. Documented the rounding of the implicit integer to
  float conversions, `parse` and matrix `convert`.
