---
sep: 097
status: accepted
proposed: 2026-12-26
approved: 2026-12-26
implemented:
superseded-by:
categories: [numerical-computing, toolchain]
depends-on: [059]
related: [096, 098]
---

# A Faster Matrix Product, Written in Sigil

> **Status:** accepted. Answers [#666](https://git.rdenadai.dev/rdenadai/sigil/issues/666). Changes how
> `matmul` of [SEP-059](059-numeric-matrices.md) works, and nothing that a program sees.

## Motivation

`a.matmul(b)` takes about half a second for two matrices with 1000 rows and columns. A better order of
the work needs less than half of that, with the same digits in the result. It can be written in Sigil, and
then the standard library shows that Sigil is fast enough for such work.

This proposal also settles how numeric code of the standard library is built. The Fourier transforms of
SEP-096 and the functions of SEP-098 need the same.

## Proposal

`a.matmul(b)` and `matrix.matmul(a, b)` become faster for `float32` and `float64`.

- **The same results, bit for bit.** Each element still adds its products from the first to the last, and
  a product and the sum after it are rounded separately, as SEP-059 promises.
- The same shapes, errors, and messages. No new name, no import, and nothing to install.
- The new loop works on small blocks that stay in the cache of the processor, and on four rows at once.

One thread, `float64`, on an Intel i7-8750H with other work running:

| Rows and columns | Today | Sigil, optimized | Sigil in a normal build |
|---|---|---|---|
| 10 | 0.7 µs | 0.3 to 0.5 µs | 1.4 µs |
| 100 | 0.45 ms | 0.18 ms | 0.9 ms |
| 1000 | 500 to 580 ms | 190 to 260 ms | 860 to 1100 ms |

The same algorithm in C takes 170 ms with `-O3` and about 300 ms with `-O2`. So Sigil costs nothing here, if it
is optimized. Without that, `matmul` would become slower than today.

## How the parts fit together

### Always optimized

A normal build does not run `opt`, the optimizer of LLVM. The C runtime does not need it: it has its own
optimized files. Numeric Sigil code gets the same treatment, and so it is fast in every build:

- The inner loops are in modules of their own, the **kernels**, in `src/std/numbers/kernels/`.
- The compiler builds them once, always with `opt -O3`, and keeps the object file in the cache where the
  objects of the C runtime are. Every later program links it.
- Only a program that uses a function with a kernel links them. That includes a transform of a list
  ([SEP-096](096-fourier-transforms.md)).

| Question | Answer |
|---|---|
| Time of a build | about one second once, after an installation or a change of the compiler. Then only the link, as for the C runtime. `opt` itself takes 0.04 s for the matrix product, and 0.15 s for the kernels of SEP-098 |
| Tools | `opt` is needed for a program with matrices also in a normal build. It comes with `llc`, in the same package |
| Errors and positions | the code around a kernel checks what it can first. A failure that only the kernel can see, such as `svd` that does not converge, comes back as a status code, and the Sigil function reports it at the line of the call |
| Memory | the Sigil function allocates and frees every buffer. A kernel only borrows the pointers |
| Self-hosted compiler | building the kernels belongs to the parity list of [#657](https://git.rdenadai.dev/rdenadai/sigil/pulls/657), with the same rules |
| `sigil test --sanitize` | needs a second object with the checks, as the C runtime has. We tried it: an element behind the end is found |
| Cache | the key has the text of the kernel, the compiler, and the version of `opt` and `llc` |
| `comptime` | the kernels are linked into the runtime that evaluates expressions. `--check` builds nothing, as today |

### From the method to the kernel

`matmul` is a method of a built-in type, so a program calls it without an import. That stays as it is:

1. The call goes to the C function that it goes to today, in `src/runtime/matrix/product.c`.
2. This function checks the shapes, makes the result, and walks through the batches of matrices with more
   than two dimensions.
3. For each pair of tables it calls a kernel. A kernel is an `extern 'C'` export of Sigil
   ([SEP-038](038-ffi.md)), so C calls it by its name.

The kernel gets the addresses of the elements as `ptr[float64]` and reads them in an `unsafe:` block. All of
this exists in Sigil. The names of the kernels start with `sigil_`, which the compiler keeps from programs, so
the modules of the standard library need an exception there.

```sigil
# One step of the product: four rows of the second matrix at once.
fn add_rows(row: ptr[float64], r0: ptr[float64], r1: ptr[float64], x0: float64, x1: float64, width: int64) -> None:
    unsafe:
        let j: int64 = 0
        loop j < width:
            row.offset(j).write(row.offset(j).read() + x0 * r0.offset(j).read() + x1 * r1.offset(j).read())
            j += 1
```

(Shortened to two rows.)

### What stays in C

| Part | Why |
|---|---|
| shapes, batches, memory, and messages of `matmul` | they are not slow, and other methods share them |
| integers | each product and each sum is checked, and the error names the element of the result. Sigil checks too, but then ends the program at the kernel, and `matrix.matmul` has to return an `Err` |
| all other methods of a matrix | nothing is gained by moving them now |

`float32` and `float64` need a kernel each: a generic function cannot take a `ptr[T]` today.

## Is C the better choice?

For `matmul` alone, yes: one loop in a file that exists would change, and the build would stay as it is. The
speed is the same. Sigil is worth the extra step because the kernels of SEP-096 and SEP-098 use it too,
because they avoid FFTW, BLAS, and LAPACK, and because each of them shows what the language can do.

## Complete example

Nothing in it is new. It becomes faster:

```sigil
import std.numbers.matrix as matrix

fn main() -> None:
    # Two people have rated three films. How much do two films have in common?
    let ratings = m![[5, 1, 0], [4, 0, 2]]
    let common = ratings.transpose().matmul(ratings)
    print(common)
    # [[41, 5, 8],
    #  [5, 1, 0],
    #  [8, 0, 4]]

    # A vector, and a shape that does not fit
    print(common.matmul(m![1, 0, 0]))                     # [41, 5, 8]
    match matrix.matmul(ratings, ratings):
        Ok(_) => print('fine')
        Err(problem) => print(problem.message)
```

## Implementation notes

- First [#679](https://git.rdenadai.dev/rdenadai/sigil/issues/679): a `for` over a range that is known only at run
  time takes 649 ms where `loop` takes 189. With the repair the kernels can use `for`.
- Then the build of the kernels, and then the product.
- The test compares every bit with today's loop, which stays in the tests: all sides from 0 to 40, some
  larger ones, vectors and batches, and values with NaN, infinities, and `-0.0`. It runs in a normal and in an
  optimized build.
- A benchmark checks that no size becomes slower, small ones included.
- The integer product does not change: the tests keep its overflow errors and the element that they name.

## Alternatives considered

- **BLAS** (OpenBLAS), as #666 proposes. About three times faster again for large matrices, but a library of
  about 45 MB, other last digits on each computer, and threads that get in the way of workers.
- **`opt` for every program, always.** Simple, and all code becomes faster. It added 11 to 150 ms to each
  build of five programs, and it changes what a build without `--optimize` means. That is a question of its own.
- **`opt` only for the functions of the standard library inside a program.** The same work again in each
  build, and LLVM has no simple way to optimize a part of a file.
- **A second kernel for newer processors** (AVX2). 0.15 instead of 0.18 ms for 100 rows, and 150 instead of
  220 ms for 1000. Two versions to build and to choose from; it can come later.

## Decisions

| Question | Decision |
|---|---|
| Does `matmul` keep its digits? | yes |
| Threads | none: workers exist for that |
| Kernels in packages of users | no. A package has `--optimize` like every program |
| Numeric code of the standard library is always optimized, and built once like the C runtime? | yes |
| Integers in Sigil too? | not now: the checked integer product stays in C |

## Not included

- Products that use a graphics card, and matrices that are mostly zeros.

## Revision history

### Update — 2026-12-28

- Consolidated the approved optimization decisions and recorded the matrix
  prerequisite. The public matmul contract stays unchanged.
- Set the approval milestone to 2026-12-26. The implementation remains pending.

### Update — 2026-12-30

- Recorded that the integer product stays in C for now, and that kernels are linked by use, also for lists.
- A kernel reports a failure as a status code, borrows its buffers, and is part of the parity list of the self-hosted compiler.
