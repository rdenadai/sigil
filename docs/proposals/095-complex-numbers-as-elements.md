---
sep: 095
status: accepted
proposed: 2026-12-26
approved: 2026-12-26
implemented:
superseded-by:
categories: [numerical-computing, type-system]
depends-on: [003, 009, 059]
related: [089, 096, 098]
---

# Complex Numbers as Elements

> **Status:** accepted. Answers [#664](https://git.rdenadai.dev/rdenadai/sigil/issues/664). Extends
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
| mathematics and the standard library | most numeric operations accept only real inputs | complex arithmetic, linear algebra, statistics, series, and clustering |
| text and documents | printable complex values | parsing and round trips through JSON, TOML, and CSV |

## Proposal

### One number

| Expression | Result for `3 - 4i` |
|---|---|
| `z.real()` | `3`, a `float64` |
| `z.imag()` | `-4`, a `float64` |
| `z.conjugate()` | `3+4i` |
| `abs(z)` | `5`, a `float64`: the distance from zero |
| `complex.parse('3-4i')` | `Ok(3-4i)` |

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
| reductions | `sum`, `prod`, `mean`, `cumsum`, `cumprod`; `var` and `std` produce real results |
| mathematical functions | `pow`, `sqrt`, `cbrt`, exponentials, logarithms, and trigonometry |
| masks | `equal`, `not_equal`, `isclose`, `is_nan`, `is_finite`, `where`, `nonzero` |
| errors: they need an order | `min`, `max`, `argmin`, `argmax`, `minimum`, `maximum`, `less` and its relatives, `clip`, `sort`, `argsort`, `unique`, `searchsorted`, `median`, `quantile`, `arange` |
| errors: only for real numbers | rounding, `linspace`, and `atan2` |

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

### Powers and mathematical functions

| Scalar API | Matrix API | Result for complex input |
|---|---|---|
| `z ** w`, `math.pow(z, w)` | `m.pow(w)`, `matrix.pow(m, w)` | elementwise principal power |
| `math.sqrt(z)`, `math.cbrt(z)` | `m.sqrt()`, `m.cbrt()` | principal square and cube roots |
| `math.exp(z)` | `m.exp()`, `m.expm1()` | natural exponential, and `exp(z) - 1` computed accurately near zero |
| `math.log(z)`, `math.log2(z)`, `math.log10(z)` | `m.log()`, `m.log2()`, `m.log10()`, `m.log1p()` | principal logarithms, with an accurate `log(1 + z)` near zero |
| `math.sin(z)`, `math.cos(z)`, `math.tan(z)` | `m.sin()`, `m.cos()`, `m.tan()` | complex trigonometry in radians |
| `math.asin(z)`, `math.acos(z)`, `math.atan(z)` | `m.asin()`, `m.acos()`, `m.atan()` | principal inverse trigonometric values in radians |

Complex overloads return `complex` or `Matrix[complex]`. Power promotes a real
scalar using the scalar conversion rules, and a `Matrix[float64]` using the
mixed matrix arithmetic rules above. Matrix power is elementwise and follows
SEP-059 broadcasting and shape checks. The scalar `**` keeps its precedence
and associativity.

- For nonzero `z`, principal power is `exp(w * log(z))`. An exactly integral
  real exponent uses exponentiation by squaring when it fits in `int64`, with a
  reciprocal for negative exponents. An exponent of zero gives `1+0i`, including
  when the base is zero. A zero base with a positive real exponent gives `0+0i`.
  A zero base with any other nonzero exponent gives NaN in both parts.
- The natural logarithm uses the magnitude and `atan2(imag, real)` as its angle.
  On the negative real axis an imaginary `+0.0` selects `+pi` and `-0.0` selects
  `-pi`. At zero the real part is negative infinity and the angle still follows
  `atan2`. The square root has a nonnegative real part and takes the sign of the
  imaginary input on that axis. A cube root uses one third of the principal
  angle, so a complex negative real and a real negative number have different
  root conventions. Inverse trigonometric functions follow the C complex math
  principal branches, including their signed-zero boundary values.
- The scalar and matrix forms share the same numerical rules. Use scaled
  algorithms for extreme values, and cover NaN, infinity, signed zero and
  branch cuts with explicit reference tests. Finite results are compared with
  tolerances. Real calls keep their real domains and return types.

```sigil
import std.numbers.math as math

let z: complex = -4
print(math.sqrt(z))                        # 0+2i
print((1 + 1i) ** 2)                       # 0+2i
let samples: Matrix[complex] = m![0, -4]
print(samples.sqrt())                      # [0+0i, 0+2i]
```

### Linear algebra

The functions of [SEP-089](089-linear-algebra.md) and the decompositions of
[SEP-098](098-decompositions.md) accept rank-two
`Matrix[complex]` inputs and keep their original entry
points. A vector or a table of right-hand sides for `solve` and `least_squares`
may be `Matrix[complex]` or `Matrix[float64]`. In a mixed call the other operand
may also be `Matrix[float64]` and is promoted with a zero imaginary part. Other
real element types use the explicit conversion rules above.

| Call | Result for complex input |
|---|---|
| `linalg.solve(a, b)`, `linalg.least_squares(a, b)` | `Result[Matrix[complex], LinalgError]`, with the vector or table convention of SEP-089 |
| `linalg.inverse(a)` | `Result[Matrix[complex], LinalgError]` |
| `linalg.determinant(a)` | `complex` |
| `linalg.rank(a)`, `linalg.norm(a)` | `int64` and `float64`, respectively |
| `linalg.cholesky(a)` | `Result[Matrix[complex], LinalgError]`, a lower-triangular factor with positive real diagonal |
| `linalg.qr(a)` | `ComplexQR { q, r }`, both complex matrices |
| `linalg.svd(a)` | `ComplexSVD { left, values, right }`, with complex matrices for the directions and a real `Matrix[float64]` of singular values |
| `linalg.eigh(a)` | `ComplexEigen { values, vectors }`, with real `Matrix[float64]` eigenvalues and complex eigenvectors |

SEP-089 supplies shape checks, singularity and rank thresholds, and failure
rules. The complex kernels use magnitudes for pivoting and scaling, the
Hermitian inner product for least squares, and the Frobenius norm based on
element magnitudes. Nonfinite inputs follow the corresponding real API's
rules. A complex NaN used to mark an unavailable numerical result has NaN in
both components.

For decompositions, `H(x)` below means `x.transpose().conjugate()`. The
reconstruction identities are `L * H(L)` for Cholesky, `Q * R` for QR,
`U * diag(s) * H(V)` for SVD and `V * diag(w) * H(V)` for `eigh`, where `*`
denotes matrix multiplication. The reduced shapes, column layout and
descending order of values follow SEP-098. `cholesky` and `eigh` require
Hermitian input. Check against the conjugate transpose using SEP-098's
symmetry tolerance, then average `a` and `H(a)` when the difference is within
tolerance. As for real input, the shape is checked first and a NaN or an infinity
before the Hermitian check ([SEP-098](098-decompositions.md#when-there-is-no-answer)).
A failure of the Hermitian check stops the program with the shape or input
diagnostic, as for real symmetric input. `cholesky` uses the existing
`LinalgError` for a matrix that fails the positive-definite or conditioning
check. QR chooses real nonnegative diagonal entries in `r`. For `svd` and
`eigh`, rotate each direction so its largest-magnitude entry is real and
nonnegative, breaking ties at the first such row. Apply the same rotation to
the paired left direction in SVD. Repeated values are compared by their
subspace and reconstruction, since the individual directions can vary.

```sigil
import std.numbers.linalg as linalg
import std.numbers.matrix as matrix

let a: Matrix[complex] = m![[2, 1i], [-1i, 2]]
let l = try linalg.cholesky(a)
print(matrix.isclose(l.matmul(l.transpose().conjugate()), a).all())  # true
print(linalg.eigh(a).values)                                        # about [3, 1]
```

### Statistics, series, and clusters

Use the existing function names and options. Where an API accepts both lists
and matrices today, its complex variant accepts a `list[complex]` or a
rank-one `Matrix[complex]` under the same shape contract. A mixed call to a
function listed below promotes `float64` observations to complex when any
observation is complex. Time coordinates, distances, and other real controls
keep their real types.

| API | Contract for complex observations |
|---|---|
| `stats.mean(values)` | Complex arithmetic mean |
| `stats.variance(values, sample=false)`, `stats.deviation(values, sample=false)` | Real mean squared magnitude of centered values, and its square root. With `sample=true` use `n - 1` as the divisor. |
| `stats.covariance(x, y, sample=false)`, `stats.correlation(x, y)` | Complex covariance using `(x - mean(x)) * conjugate(y - mean(y))`. Correlation divides by the two real standard deviations and produces complex NaN when either deviation is zero. |
| `stats.distance(a, b, kind)`, `stats.distances(a, b, kind)` | Real distances. `distances` compares rows and returns `Matrix[float64]`. |
| `series.interpolate(x, y, at, outside)` | Complex heights `y` with real `x` and real query positions. Interpolate both components with the same weights. The shape of `at` selects a scalar, list or matrix result. |
| `series.integrate(y, x, step)` | Complex result from integrating both components over the same real coordinate sequence or step |
| `series.differences(values)`, `series.moving_average(values, window)` | Complex output with the existing window and output length rules |
| `series.convolve(values, kernel, overlap)` | Complex linear convolution. Multiply directly with zero extension and keep SEP-088's `Full`, `Same`, and `Valid` slices. |
| `series.correlate(values, pattern, overlap)` | Complex correlation with conjugation of the second operand. Keep SEP-088's lag order and slices. |
| `cluster.nearest(points, to, count, kind)` | `list[Neighbor]` with real distances and the original row-index tie break |
| `cluster.kmeans(points, count, seed, rounds)` | `ComplexClusters` with complex centers, real `spread`, and the existing labels, `finished`, and `label(point)` behavior |

For `Matrix[complex].var(axis, ddof)` and `.std(axis, ddof)`, use the same
squared magnitudes as `stats.variance` and the divisor `n - ddof`. A whole
reduction returns `float64`. An axis reduction retains the axis at size one
and returns `Matrix[float64]`. Use SEP-059's checks for axes and sample sizes.
Ordering-based statistics such as `median`, `quantile`, and `describe` reject
complex inputs. Their diagnostic can suggest passing magnitudes explicitly.

For Euclidean, Manhattan and Chebyshev distances, use the magnitudes of the
component differences. Cosine distance is one minus the real part of the
normalized Hermitian inner product, with the same clamp and zero-vector
behavior as for real values. Hamming counts unequal complex elements and
retains the real API's NaN behavior. `kmeans` uses squared Euclidean distance
with centers computed as componentwise means. Keep SEP-090's seed, ties,
nonfinite input checks and cluster numbering. Matrix inputs to clustering and
`stats.distances` have two axes, as in the real API. For convolution and
correlation the first argument selects a list or matrix result, as in SEP-088.

```sigil
import std.numbers.cluster as cluster
import std.numbers.series as series
import std.numbers.stats as stats

let values: Matrix[complex] = m![1 + 1i, 1 - 1i]
print(stats.mean(values))                        # 1+0i
print(stats.variance(values))                    # 1
let pattern: Matrix[complex] = m![1i]
print(series.correlate(values, pattern))         # [1-1i, -1-1i]
let points = values.reshape([2, 1])
print(cluster.kmeans(points, 1).centers)         # [[1+0i]]
```

Reference contracts for the real APIs are [SEP-087](087-statistics.md),
[SEP-088](088-series-of-measurements.md), and [SEP-090](090-neighbors-and-clusters.md).
NumPy documents the [real variance of complex values](https://numpy.org/doc/stable/reference/generated/numpy.var.html).

### Special values

| Case | Result |
|---|---|
| equality | both parts are equal. NaN is not equal to itself, and `-0.0` equals `0.0` |
| `a * b` | the usual formula, with each product rounded. An infinity can give a NaN |
| `a / b` | scaled, so that `1e200+1e200i` divided by itself is `1`, as today |
| `z + x`, `z - x`, `z * x`, `z / x` with a real `x` | each part by itself, so `2 * z` doubles both parts, also beside an infinity. Today `x` becomes `x+0i` first |
| `z / 0` while the program runs | each part divided by zero: an infinity or a NaN, as for floats. Today it ends the program |
| `z / 0` with a literal zero | an error (E0380), as today |
| `abs(z)` | does not overflow before the result does |
| text of a negative zero | `1-0i`, as today |

A matrix gives the same results as single numbers, in every element.

### Text and interchange

`complex.parse(text: string) -> Result[complex, string]` follows the numeric
static method convention of [SEP-058](058-core-protocols.md). `complex(text)`
uses the same parser and reports a failed conversion the same way as the other
numeric text conversions.

- Accept a real component alone, an imaginary component with the suffix `i`, or
  both in `real+imagi` or `real-imagi` form. `i`, `+i`, and `-i` have unit
  magnitude. Allow surrounding whitespace and whitespace around the separator
  between components. A sign in an exponent remains part of its component.
  Each numeric component follows the `float64` parser's digits, exponent and
  range rules. Accept `inf` and `nan` in each component, with a sign where
  present. Require the complete input to match and report malformed text as
  `Err` with a message identifying the expected complex value.
- The canonical text uses a real component, a `+` or `-` before the imaginary
  component, and a lowercase `i`. Print and CSV emit each finite component with
  enough digits to parse back to the same `float64`, including signed zero.
  `inf` and `nan` retain their numerical category. A NaN payload has no text
  representation. The examples use `3-4i` for the canonical text of `3 - 4i`.

| Format | Representation | API |
|---|---|---|
| JSON | Object with numeric `real` and `imag` fields, for example `{"real":3.0,"imag":-4.0}` | `json.dump(z)` and `json.parse_as[complex](text)` via `ToJson` and `FromJson` |
| TOML | Table with numeric `real` and `imag` fields, for example `value = { real = 3.0, imag = -4.0 }` when nested | `toml.dump` and `toml.parse_as` via the same protocols. A top-level complex value uses the two fields as top-level keys. |
| CSV | One cell with canonical complex text, for example `3-4i` | `csv.dump`, `dump_rows`, `write`, and `write_rows` accept complex cells on their existing entry points. Read a cell as text and call `complex.parse`. |

Typed JSON and TOML decoding checks that both fields are present and numeric,
and reports missing or invalid parts through the existing format errors. Any
additional fields follow the existing record decoder policy. Untyped readers
return the ordinary documents or cells. Nested typed records and supported
collections use the same encoding for each complex value. JSON reports a
serialization error for a nonfinite component. TOML uses its native `inf` and
`nan` values. CSV uses the text tokens above and the normal delimiter and
quoting rules. Its writers retain the accepted row types and add support for
rows with complex cells alongside the existing cell types. Matrix document
representations follow the existing collection serialization contract. For an
explicit list representation, use the checked `to_list` or `to_nested`
conversion and the matching matrix constructor on read.

```sigil
import std.formats.csv as csv
import std.formats.json as json
import std.formats.toml as toml

let z = try complex.parse('3 - 4i')
let json_text = try json.dump(z)
let from_json = try json.parse_as[complex](json_text)
let toml_text = try toml.dump(z)
let from_toml = try toml.parse_as[complex](toml_text)
let csv_text = try csv.dump_rows([[z]])
let rows = try csv.parse_rows(csv_text)
print(try complex.parse(rows.get(0).get(0)))       # 3-4i
```

### Layout

An element is two `float64`, first the real part and then the imaginary one, with nothing between
them: 16 bytes. In a list, an array, and a matrix they follow each other. This is `double _Complex` of
C. The elements of a matrix start at a multiple of 16 bytes, as today.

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
- Implement the expanded scope in reviewable changes under this SEP. Deliver
  storage and scalar/matrix operations first, then standard-library consumers,
  parsing and interchange. Implement the complex decomposition variants
  alongside or after their real kernels from SEP-098.
- Compare arithmetic against exact fractions where possible, and check
  transcendental functions and statistical results against reference values.
  Cover branch cuts, signed zero, large and small magnitudes, shape and axis
  checks, singular and ill-conditioned systems, reconstruction and Hermitian
  orthogonality, odd and even correlation kernels, and seeded clustering.
- Exercise valid and malformed complex text, JSON/TOML typed round trips,
  nonfinite values, CSV quoting, and mixed real and complex records and
  collections. Run ASan with complex values in every supported container and
  across closures, generators, and workers. Publish runnable examples and
  guide updates for the complete proposal.

## Alternatives considered

- **`complex64` and `complex128`**, as in NumPy. Half the memory for the first one, and a choice for
  everyone.
- **`z.real` without brackets**, as in Python. Numbers in Sigil have methods and no fields, and a matrix
  computes its parts anew.
- **An order by the real part and then the imaginary one**, as NumPy sorts. No question has that as its
  answer, and `abs` says what is meant.
- **An explicit branch argument for roots and logarithms.** The principal
  branch gives one predictable result and callers can derive other branches
  from it.

## Decisions

| Question | Answer |
|---|---|
| Methods or fields for the parts? | methods, and `abs(z)` as for every number |
| Infer `Matrix[complex]` from a literal? | no: a literal without a type is a `Matrix[float64]`, whatever is in it |
| `transpose` with the conjugate? | no: it only moves elements |
| Does `matmul` of two vectors conjugate the left one? | no: write `a.conjugate().matmul(b)` |
| `var` and `std`? | real results based on the magnitudes of centered values |
| `std.numbers.linalg` with complex matrices? | part of this SEP. Extend the functions of SEP-089 and the decompositions of SEP-098. |
| Which branch should maths use? | principal values, with signed-zero boundary rules |
| What is the interchange representation? | named components in JSON and TOML, canonical complex text in CSV |
| `z / 0` ends the program today, and for floats it is an infinity. Which one for `complex`? | an infinity or a NaN, for one number and for a matrix: one wrong element should not end a program with a million good ones |
| `complex` cannot be a key, but `hash(z)` works today and `complex` counts as `Hashable`. Keep that? | no: it is not `Hashable`, and `hash(z)` is an error. Then one rule explains all of it |
| May a `Matrix[float64]` meet complex values without `convert`? SEP-059 asks for equal element types | yes: nothing is lost, and most formulas with complex numbers have real ones too |

## Revision history

### Update — 2026-12-28

- Recorded the accepted complex element design and its dependencies on primitives,
  collections and matrices. Linked decompositions directly.
- Set the approval milestone to 2026-12-26. The implementation remains pending.

### Update — 2026-12-30

- The Hermitian check comes after the shape and nonfinite checks, as for real input.
