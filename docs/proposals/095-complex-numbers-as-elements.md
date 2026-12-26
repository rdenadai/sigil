---
sep: 095
status: proposed
proposed: 2026-12-26
approved:
implemented:
superseded-by:
---

# Complex Numbers as Elements

> **Status:** proposed. Answers [#664](https://git.rdenadai.dev/rdenadai/sigil/issues/664). Extends
> [SEP-003](003-primitive-types.md), [SEP-009](009-collections.md), and [SEP-059](059-numeric-matrices.md).

## Motivation

Sigil has `complex`, a number with a real and an imaginary part of `float64`: `1 + 2i`. A program can
compute with one and print it, but not read its parts, and no list, array, map, or matrix holds one.
Fourier transforms (SEP-096) and electric circuits need many of them.

`complex` is extended. There is no second complex type, so there is one precision.

| | Today | With this proposal |
|---|---|---|
| literals, `+ - * /`, `==`, `print`, fields, tuples | work | the same, but for [special values](#special-values) |
| the parts, the conjugate, the distance from zero | nothing gives them | methods, and `abs(z)` |
| element of a list or an array, value of a map | error (E0381) | works |
| element of a matrix | error (E0372) | works |

## Proposal

### One number

| Expression | Result for `3 - 4i` |
|---|---|
| `z.real()` | `3`, a `float64` |
| `z.imag()` | `-4`, a `float64` |
| `z.conjugate()` | `3+4i` |
| `abs(z)` | `5`, a `float64`: the distance from zero |

They are methods, as `date.year()` is, and `abs` is the function that all numbers have. A matrix has
`m.abs()` today, and gets the other three. The angle is `math.atan2(z.imag(), z.real())`.

### Collections

- A list, an array, and the values of a map hold `complex`, and tuples, records, `Option`, and unions
  that contain one. A real number in such a literal becomes complex: `let zs: list[complex] = [1, 2i]`.
- `contains`, `==`, and all else that asks whether two values are equal works.
- `complex` has no order. `<`, `min`, `max`, and `list.sort` stay errors (E0300, E0307).
- It cannot be a key of a map or an element of a set (E0305), and neither can a tuple or a record that
  contains one.

### Matrices

```sigil
let waves: Matrix[complex] = m![[1 + 2i, 3], [0, -1i]]
let halves = waves / 2
let lengths = waves.abs()       # a Matrix[float64]
```

A `Matrix[complex]` follows SEP-059: shapes, axes, broadcasting, copies, and errors are the same.

| Group | With `complex` |
|---|---|
| literals and creation | `m![...]` with a written type, `zeros`, `ones`, `full`, `scalar`, `eye`, `*_like`, and `from_*` |
| elements and conversion | `get`, `set`, `to_*`, `copy`; `dtype()` is `'complex'` |
| shapes | all. `transpose` does not conjugate: write `m.transpose().conjugate()` |
| arithmetic | `+ - * /`, the checked functions, `negate`, `matmul` |
| parts | `real()`, `imag()`, and `abs()` give a `Matrix[float64]`, `conjugate()` a `Matrix[complex]` |
| reductions | `sum`, `prod`, `mean`, `cumsum`, `cumprod` |
| masks | `equal`, `not_equal`, `isclose`, `is_nan`, `is_finite`, `where`, `nonzero` |
| errors: they need an order | `min`, `max`, `argmin`, `argmax`, `minimum`, `maximum`, `less` and its relatives, `clip`, `sort`, `argsort`, `unique`, `searchsorted`, `median`, `quantile`, `arange` |
| errors: only for real numbers | rounding, `linspace`, `atan2`, `var`, `std`, `pow`, roots, exponents, logarithms, and trigonometry |

- The errors are E0300 and name a way out: `matrix.max needs an order, and complex numbers have none`,
  with the help `Take the distance from zero first, as in m.abs().max()`.
- `m![1 + 2i]` without a type stays an error, because a matrix without one holds `float64`. The help
  says to write `Matrix[complex]`.
- `isclose` compares the distance of two numbers with the tolerance. `is_nan` is true when one part is
  NaN, and `is_finite` when both are finite.
- `real`, `imag`, and `conjugate` of a real matrix are errors (E0362).

#### Real and complex together

A `float64` or a `Matrix[float64]` can stand beside complex values in `+ - * /`, their checked
functions, and `matmul`. The result is a `Matrix[complex]`. So `re + im * 1i` builds a matrix from two
parts, and `t.cos() + t.sin() * 1i` is a rotation.

Everything else needs one element type, as today. A `float32` or an integer matrix needs
`try m.convert[complex]()`, which gives an `Err` for an `int64` that `float64` cannot hold. `m *= 1i` is
an error for a real `m`, whose type would change. `convert` from complex to real is a compile-time
error that names `real()` and `abs()`: it would lose the imaginary part.

### Special values

| Case | Result |
|---|---|
| equality | both parts are equal. NaN is not equal to itself, and `-0.0` equals `0.0` |
| `a * b` | the usual formula, with each product rounded. An infinity can give a NaN |
| `a / b` | scaled, so that `1e200+1e200i` divided by itself is `1`. Today it is NaN |
| `z + x`, `z - x`, `z * x`, `z / x` with a real `x` | each part by itself, so `2 * z` doubles both parts, also beside an infinity. Today `x` becomes `x+0i` first |
| `z / 0` while the program runs | each part divided by zero: an infinity or a NaN, as for floats. Today it ends the program |
| `z / 0` with a literal zero | an error (E0380), as today |
| `abs(z)` | does not overflow before the result does |
| text of a negative zero | `1-0i`. Today it is `1+-0i` |

A matrix gives the same results as single numbers, in every element.

### Layout

An element is two `float64`, first the real part and then the imaginary one, with nothing between
them: 16 bytes. In a list, an array, and a matrix they follow each other. This is `double _Complex` of
C, `fftw_complex`, and the complex type of BLAS and LAPACK in double precision. The elements of a
matrix start at a multiple of 16 bytes, as today.

Only the standard library uses that. A `complex` in an `extern 'C'` declaration stays an error (E0333).

## Complete example

```sigil
import std.numbers.matrix as matrix

fn main() -> Result[None, Error]:
    # A resistor, a coil, and a capacitor in a row, with alternating current.
    let parts: map[string, complex] = {'resistor': 30, 'coil': 50i, 'capacitor': -10i}
    let total: complex = 0
    for name, part in parts:
        print(`{name}: {abs(part)} ohm`)
        total += part
    print(total)                                          # 30+40i
    print(abs(total))                                     # 50

    # Two sources, each with its own angle.
    let volts: Matrix[complex] = m![100, 50i]
    let amperes = volts / total
    print(amperes)                                        # [1.2-1.6i, 0.8+0.6i]
    print(amperes.abs())                                  # [2, 1]
    let watts = (volts * amperes.conjugate()).real()
    print(watts)                                          # [120, 30]
    print(watts.sum())                                    # 150

    # A real matrix that swaps the two, and a matrix from two parts.
    let swap = m![[0, 1], [1, 0]]
    print(swap.matmul(amperes))                           # [0.8+0.6i, 1.2-1.6i]
    let again = amperes.real() + amperes.imag() * 1i
    print(matrix.isclose(again, amperes).all())           # true

    let samples: list[complex] = try amperes.to_list()
    print(samples.contains(1.2 - 1.6i))                   # true
    return Ok(None)
```

## Implementation notes

- A `complex` variable is a pointer to its two parts today, and that is why collections refuse it. An
  element has to hold the two parts themselves.
- The runtime gets one more element type for matrices. The loops for `+ - * /` stay in compiled code,
  as for the other types.
- Single numbers and matrices use the same rule for the product and for the quotient.
- Tests compare results with exact fractions, and ASan runs with complex values in every container, in
  closures, generators, and workers. `z.equals(w)` frees memory twice today, and is repaired first.

## Alternatives considered

- **`complex64` and `complex128`**, as in NumPy. Half the memory for the first one, and a choice for
  everyone.
- **`z.real` without brackets**, as in Python. Numbers in Sigil have methods and no fields, and a matrix
  computes its parts anew.
- **An order by the real part and then the imaginary one**, as NumPy sorts. No question has that as its
  answer, and `abs` says what is meant.
- **`exp` and `sqrt` for complex numbers.** A root has two answers, and a rule has to choose one.
  `t.cos() + t.sin() * 1i` covers what signals need.

## Decisions

| Question | Recommendation |
|---|---|
| Methods or fields for the parts? | methods, and `abs(z)` as for every number |
| Infer `Matrix[complex]` from a literal? | no: a literal without a type is a `Matrix[float64]`, whatever is in it |
| `transpose` with the conjugate? | no: it only moves elements |
| Does `matmul` of two vectors conjugate the left one? | no: write `a.conjugate().matmul(b)` |
| `var` and `std`? | errors for now: that the variance of complex numbers is real surprises many |
| `std.numbers.linalg` with complex matrices, now or later? | later, with LAPACK (#667), instead of a second version of our own C. Until then it is an error (E0307) |

## Decisions for review

| Question | Recommendation |
|---|---|
| `z / 0` ends the program today, and for floats it is an infinity. Which one for `complex`? | an infinity or a NaN, for one number and for a matrix: one wrong element should not end a program with a million good ones |
| `complex` cannot be a key, but `hash(z)` works today and `complex` counts as `Hashable`. Keep that? | no: it is not `Hashable`, and `hash(z)` is an error. Then one rule explains all of it |
| May a `Matrix[float64]` meet complex values without `convert`? SEP-059 asks for equal element types | yes: nothing is lost, and most formulas with complex numbers have real ones too |

## Not included

- Complex matrices in `std.numbers.linalg`, `stats`, `series`, and `cluster`.
- `**`, roots, logarithms, and trigonometry of complex numbers, and `complex.parse(text)`.
- A form in JSON, TOML, and CSV. A record can write the two parts.
