---
sep: 097
status: proposed
proposed: 2026-12-26
approved:
implemented:
superseded-by:
---

# Fast Matrix Products with BLAS

> **Status:** proposed. Answers [#666](https://git.rdenadai.dev/rdenadai/sigil/issues/666). Extends
> [SEP-059](059-numeric-matrices.md). The second part needs [SEP-094](094-native-dependencies.md).

## Motivation

`a.matmul(b)` takes about half a second for two matrices with 1000 rows and columns. BLAS, the library
behind NumPy, takes a tenth of that. It adds in another order and rounds less often, so its last
digits differ, and SEP-059 promises the order and the rounding of `matmul`.

We measured how much of that speed needs BLAS. Most of it does not.

## What we measured

Two square matrices of `float64`, one thread, the time of one product:

| Rows and columns | `matmul` today | a better loop, same digits | OpenBLAS |
|---|---|---|---|
| 10 | 0.4 µs | 0.5 µs | 0.3 µs |
| 30 | 7 µs | 4 µs | 3 µs |
| 100 | 0.25 ms | 0.11 ms | 0.07 ms |
| 300 | 8 ms | 3 ms | 1.6 ms |
| 1000 | 570 ms | 110 to 140 ms | 50 to 60 ms |

- The better loop is an experiment in C, not part of Sigil. It works on small blocks that stay in the
  registers and in the cache of the processor. Each element still adds its products from the first to
  the last, so all results above were the same as today, bit for bit. OpenBLAS differed by up to 4e-14.
- With six threads OpenBLAS needs 0.04 ms for 100 rows and 29 ms for 1000. That is about twice as
  fast, for three times the work of the processor.
- With six workers that multiply at once, OpenBLAS is 4 to 10 times slower with its twelve threads
  than with one.
- The BLAS that a Linux system has by default, the reference version, is as slow as `matmul` today.

This was one computer (Intel i7-8750H, OpenBLAS 0.3.29) with other work running, so read the numbers
as sizes and not as exact times. `float32` and ARM processors were not measured.

## Proposal

There are two parts, and each can be approved without the other.

### Part 1: a faster `matmul`

`a.matmul(b)` and `matrix.matmul(a, b)` get the better loop for `float32` and `float64`.

- Nothing changes for a program: the same results, errors, and shapes, on every processor.
- There is nothing to install, and no new name to learn.
- Integers keep the loop they have. It checks each product and each sum.
- Small matrices, up to about 16 rows, keep today's loop, which is faster there.
- On an Intel or AMD processor the runtime asks once whether it has AVX2. Without it the loop still
  takes less than half of today's time for 1000 rows.

### Part 2: `linalg.fast_matmul` with BLAS

For programs that multiply large matrices all day, and do not need the same last digit everywhere:

```sigil
import std.numbers.linalg as linalg

fn main() -> None:
    let a = m![[1, 2], [3, 4]]
    let b = m![[2, 0], [0, 2]]
    print(linalg.fast_matmul(a, b))                       # [[2, 4], [6, 8]]
```

| Question | Answer |
|---|---|
| Result | the same as `a.matmul(b)`, except for the last digits |
| Shapes | all that `matmul` takes: vectors, tables, and more dimensions. A wrong shape ends the program |
| Types | two matrices of `float64` or two of `float32`; `complex` when [#664](https://git.rdenadai.dev/rdenadai/sigil/issues/664) is done. An integer matrix is a compile-time error that names `matmul` |
| How far the digits differ | about as far as `matmul` is from the exact result. Compare with `matrix.isclose` |
| The same program twice | the same digits on one computer with one version of the library. Another processor can give others |
| NaN and infinity | a row and a column without them never give one, unless the sum is too large. With them, use `matmul` when it matters whether the result is NaN or infinite |
| The inputs | never changed |
| A side of length 0 | as in `matmul`, without a call of the library |
| A side above 2 147 483 647 | the loop of Part 1 does the work: the library counts with 32 bits |

**Threads.** One product uses one thread, so workers stay independent and a program takes the share of
the computer that it asks for. Who wants more sets `OPENBLAS_NUM_THREADS`, the variable that OpenBLAS has
already. Sigil gets no option of its own.

**The library.** OpenBLAS 0.3.20 or later, with the BSD license. Only a program that uses
`linalg.fast_matmul`, directly or through a package, needs it. When it is missing, the build ends:

```text
Error: linalg.fast_matmul needs OpenBLAS 0.3.20 or later, and the C compiler does not find cblas.h
Debian, Ubuntu: sudo apt install libopenblas-dev
Fedora: sudo dnf install openblas-devel
Help: docs/lang/std/numbers/linalg.md
```

There is no silent change to another loop. A program would become slower, and give other digits, for a
reason that nobody sees.

## Recommendation

**Do Part 1 now, and wait with Part 2.** Part 1 brings `matmul` to about twice the time of OpenBLAS for
everyone, for free. Part 2 brings the other half, for matrices with hundreds of rows, and asks for a
library of about 45 MB. If SEP-098 ([#667](https://git.rdenadai.dev/rdenadai/sigil/issues/667))
brings LAPACK one day, OpenBLAS comes with it, and Part 2 is then a small step.

## Complete example

A recommendation from ratings. With Part 1 alone the program uses `matmul` twice, and with Part 2 it can
choose:

```sigil
import std.numbers.linalg as linalg
import std.numbers.matrix as matrix

fn main() -> None:
    # Two people have rated three films.
    let ratings = m![[5, 1, 0], [4, 0, 2]]

    # How much two films have in common: the same digits on every computer.
    let common = ratings.transpose().matmul(ratings)
    print(common)
    # [[41, 5, 8],
    #  [5, 1, 0],
    #  [8, 0, 4]]

    # The same with BLAS, for a table with thousands of films.
    let quick = linalg.fast_matmul(ratings.transpose(), ratings)
    print(matrix.isclose(quick, common).all())            # true

    # One person against all films: a vector works too.
    print(linalg.fast_matmul(common, m![1, 0, 0]))        # [41, 5, 8]
```

## Implementation notes

- Part 1 changes `src/runtime/matrix/product.c`. It needs one block of the second matrix as a copy, 16 KiB.
  A product and the sum after it stay two operations, so the combined instruction of new processors
  (FMA) is not used. That is a good part of what is left to OpenBLAS.
- Its test compares every bit with today's loop, for all sides from 0 to 40, some larger ones, and
  values with NaN, infinities, and `-0.0`.
- Part 2 adds one entry to the table of SEP-094: `openblas`, `cblas.h`, `cblas_dgemm`. Matrices lie row by
  row in memory without gaps, as BLAS can read them, so nothing is copied.
- Its tests compare with exact fractions, and with `matmul` within a bound that grows with the length of
  the sum.

## Alternatives considered

- **`matmul` itself calls BLAS.** No new name, but the promise of SEP-059 is gone: a test that
  compares digits passes on one computer and fails on the next.
- **BLAS when it is installed, and our loop when not.** The same program gives other digits on two
  computers, and nobody knows why.
- **An option**, `a.matmul(b, exact=false)`. A method that needs a library only for one value of an option
  is hard to explain, and harder to build.
- **`linalg.matmul`**, as #666 proposes. Then two functions with the same name differ in the last digits.
  `fast_matmul` says what it gives.
- **Any library with the interface of BLAS.** The default one of Linux is not faster than what we have, so
  a program would need a library and gain nothing.
- **Threads in our own loop.** Workers exist for that, and the numbers above show how the two get in each
  other's way.

## Decisions

| Question | Recommendation |
|---|---|
| Does `matmul` keep its digits? | yes |
| Threads of one product | one. `OPENBLAS_NUM_THREADS` changes it |
| Library missing | the build ends with the message of SEP-094 |
| `float64` with `float32` | a compile-time error, as in `matmul` |
| Names of BLAS such as `dgemm`, and its factors alpha and beta | not visible |

## Decisions for review

| Question | Recommendation |
|---|---|
| Part 1: a faster `matmul` with the same digits, now? | yes |
| Part 2: BLAS as well, now or later? | later, when somebody waits for products with many hundreds of rows, or together with LAPACK |
| The name in Part 2: `linalg.fast_matmul` or `linalg.matmul`? | `fast_matmul` |

## Not included

- Products that use a graphics card, and matrices that are mostly zeros.
