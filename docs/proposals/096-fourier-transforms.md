---
sep: 096
status: accepted
proposed: 2026-12-26
approved: 2026-12-26
implemented:
superseded-by:
categories: [numerical-computing]
depends-on: [095]
related: [088, 097]
---

# Fourier Transforms

> **Status:** accepted. Answers [#665](https://git.rdenadai.dev/rdenadai/sigil/issues/665). Needs
> SEP-095 (`complex` as an element), and is fast in a normal build with SEP-097.

## Motivation

A sound, a vibration, or a daily temperature is a row of values over time. The question is often which
frequencies are in it. The Fourier transform gives the answer, and is hard to write well: the short
version takes an hour or more for a million values.

## Proposal

```sigil
import std.numbers.fft as fft

fn main() -> None:
    let spectrum = fft.rfft([1.0, 0.0, -1.0, 0.0])
    print(spectrum)                                       # about [0, 2, 0], as complex numbers
    print(fft.irfft(spectrum, length=4))                  # about [1, 0, -1, 0]
```

| Function | Result |
|---|---|
| `fft(values, axis)` | the spectrum, as many complex numbers as values |
| `ifft(spectrum, axis)` | the values of a spectrum, complex |
| `rfft(values, axis)` | the first half of the spectrum of real values, `length // 2 + 1` numbers. The other half mirrors it |
| `irfft(spectrum, length, axis)` | the real values of such a half |
| `fftn(values, axes)` | the spectrum along several axes, all of them without `axes` |
| `ifftn(spectrum, axes)` | the values of it |
| `frequencies(length, step=1.0, spectrum=Spectrum.Full)` | the frequency of each number in a spectrum |

- `axis` is optional. Without it the last one is transformed, so each row of a matrix is a signal of its
  own. As everywhere, axes start at 0 and are not negative.
- A list gives a list and a matrix a matrix, as in `std.numbers.series`. `fftn` and `ifftn` take
  only matrices. The input does not change.
- The input holds `complex` or real numbers, and `rfft` takes only real ones. As in `std.numbers.linalg`,
  `float32` and small integers become `float64`, and an `int64` matrix needs `convert`. There is one
  precision, so a result holds `complex`, or `float64` from `irfft`.
- `irfft` needs `length`, because a half of 3 numbers belongs to 4 values, and to 5. The spectrum of real
  values has no imaginary part at frequency 0, and none in the middle of an even length. `irfft`
  does not read it.
- `step` is the time between two values, as in `integrate`. The enum `Spectrum` says to which function
  the frequencies belong: `Full` to `fft`, in its order with the negative ones last, and `Half` to
  `rfft`. In the middle of an even length `Full` has the negative frequency, and `Half` the positive
  one, as in NumPy.

### Size of the results

The way there adds, and the way back divides by the length. So `ifft(fft(x))` is about `x`, and a wave
of height 1 is `length / 2` high in `rfft`. With several axes, the way back divides by the product of
their lengths. For another convention, multiply: `fft.fft(m) / math.sqrt(length)`.

### Lengths

Every length works, also an odd or a prime one, and none is filled up or cut. One with only small
factors, such as 86400, is about seven times as fast as a prime beside it. To fill up a signal, use
`matrix.concatenate([m, matrix.zeros([n])], 0)`.

### When it does not fit

No function returns a `Result`. Whether a transform exists depends on the shapes and never on the
numbers, so a wrong call is a mistake in the program and ends it, as in `matmul`.

| Case | What happens |
|---|---|
| no values along the axis | ends the program |
| `irfft` with a `length` below 1, also when the spectrum has `length // 2 + 1` numbers | ends the program |
| another axis of length 0 | an empty matrix, as for `sum` |
| a matrix of rank zero (also with `axes` empty), an axis that does not exist, the same axis twice in `axes` | ends the program |
| `axes` is an empty list | the values as they are, as complex numbers |
| `irfft` with a spectrum that is not `length // 2 + 1` long | ends the program |
| `frequencies` with a `length` below 1, or a `step` that is not finite and above 0 | ends the program |
| a NaN or an infinity | no error. The numbers of its row have no meaning then, and are NaN or infinite |
| no memory | ends the program, as for every matrix |

```sigil
fft.irfft(m![1], length=0)             # ends the program
fft.rfft(matrix.zeros([0, 4]))         # no signals: shape [0, 3]
fft.fftn(m![[1, 2]], [])               # no axes: [[1+0i, 2+0i]]
```

```text
Runtime error: fft.irfft: length 6 needs 4 numbers along axis 0, and the shape is [3]
  --> filter.sl:9:11
```

### How exact

About 15 digits are right, measured from the typical size of the results, and
[that holds for primes too](#what-we-measured). Compare with `matrix.isclose`, and give it an `atol`:
beside large numbers, a zero comes out as `1e-14`. The same call gives the same digits each time, with
`--optimize` and without. Another computer can give other last digits, because sine and cosine come from
its C library.

## How it works

The module is written in Sigil, in `src/std/numbers/`. There is no C and no library to install.

- **A length with small factors** is divided into them, for example 1000 into 2, 4, 5, 5, and 5. Each
  factor is one pass over the values (the method of Stockham), and factors 2 and 4 have passes of their
  own.
- **A length with a prime factor above 50** becomes a convolution (the method of Bluestein). That takes
  three transforms of a length with small factors, at least twice as long. It is slower, but the time
  still grows with `n log n` and not with the square of the length.
- **Real values** of an even length are read as half as many complex ones, so `rfft` and `irfft` do about
  half of the work.

### What we measured

A throwaway version in Sigil, one row of complex values, one thread. FFTW 3.3.10 did the same work, and
its time includes the plan that each call needs, for a length that it has seen before. Times in milliseconds:

| Values | Sigil, `--optimize` | Sigil, normal build | FFTW | Typical error, Sigil | FFTW |
|---|---|---|---|---|---|
| 1000 | 0.03 | 0.10 | 0.02 | 6e-16 | 2e-16 |
| 1009, a prime | 0.10 | 0.27 | 0.15 | 8e-16 | 5e-16 |
| 1024 | 0.01 | 0.04 | 0.01 | 3e-16 | 2e-16 |
| 65536 | 1.9 | 5.4 | 0.6 | 3e-16 | 2e-16 |
| 65537, a prime | 14 | 38 | 8 | 9e-16 | 5e-16 |
| 86400 | 2.0 | 8.9 | 1.2 | 8e-16 | 2e-16 |
| 1000003, a prime | 390 | 780 | 240 | 9e-16 | 7e-16 |
| 1048576 | 45 | 110 | 41 | 2e-16 | 2e-16 |

- The error is measured against sums with more digits, for up to 100 numbers of each spectrum, and
  divided by the typical size of a number in it. The largest single error was 5e-15.
- **Primes lose very little:** about four times the error of a power of two, which is less than one
  digit.
- A prime needs more memory while it works: about 170 MB for the million values above, which have 16
  MB themselves. A length with small factors needs about twice the size of the values.
- This was one computer (Intel i7-8750H). `rfft` and several axes were not measured.

### Two conditions for the speed

- A normal build does not run the optimizer of LLVM, and is two to four times slower. SEP-097 specifies
  that the numeric functions of the standard library are always optimized, and this module is one of them.
- A `for` loop over a range that is known only at run time is not turned into vector instructions today
  ([#679](https://git.rdenadai.dev/rdenadai/sigil/issues/679)). The measured version uses `loop` instead.
  With the repair, the module can use `for`.

Without the two, all results are the same, only later.

## Complete example

```sigil
import std.numbers.fft as fft
import std.numbers.math as math
import std.numbers.matrix as matrix
from std.numbers.fft import Spectrum

fn main() -> None:
    # One second of a tone of 5 Hz with a hum of 60 Hz, measured 200 times.
    let times = matrix.arange(0, 200, 1) * 0.005
    let tone = (times * 2 * math.PI * 5).sin()
    let hum = (times * 2 * math.PI * 60).sin() * 0.3
    let signal = tone + hum

    let spectrum = fft.rfft(signal)
    let hertz = fft.frequencies(200, step=0.005, spectrum=Spectrum.Half)
    print(spectrum.shape())                               # [101]

    # The strongest frequency, and how high its wave is.
    let strongest = spectrum.abs().argmax()
    print(hertz.get([strongest]))                         # 5
    print(spectrum.abs().max() * 2 / 200)                 # about 1

    # Without everything from 20 Hz on, only the tone is left.
    let low = matrix.where(matrix.less(hertz, 20), spectrum, 0)
    let clean = fft.irfft(low, length=200)
    print(matrix.isclose(clean, tone, atol=1e-9).all())   # true

    # Each row is a signal of its own.
    let both = matrix.stack([tone, hum], 0)
    print(fft.rfft(both).shape())                         # [2, 101]
```

## Implementation notes

- The passes read and write through `ptr[float64]` in `unsafe:`. They get the address of the first
  element of a matrix or a list as SEP-097 describes, and no program can call that. The two parts of a
  `complex` lie next to each other (SEP-095).
- Each row is copied into a work space, transformed, and copied to the result. So an axis that is not the
  last one needs nothing special, and the input does not change. The work space is a matrix, so it is
  freed like every value.
- The sines and cosines are computed once for a call, and used for all rows. Many short signals belong
  in the rows of one matrix. About `2 * sqrt(n)` of them are computed, and the others are products.
- There is no state between calls, so workers need no lock. A program that waits for others gives a long
  transform to a worker.
- Tests: an impulse, constants, and waves with known spectra; every length from 1 to 64 and some larger
  primes against the plain sum of the definition; every axis of three; both ways back; and ASan. The
  transform of the example was checked with the plain sum.

## Alternatives considered

- **FFTW.** Up to about three times as fast as the measured version, and one more thing to install. Its license
  is the GPL, version 2 or later, or a commercial one, and the GPL would then cover each program that uses
  the module and is given to others.
- **PocketFFT**, which NumPy uses. The BSD license asks for little and it could be part of the runtime, but
  it is some thousand lines of C to keep. We did not measure it.
- **An option for the size of the results**, as `norm` in NumPy. One multiplication does the same, and
  is easier to read.
- **An object for a plan**, that a program makes once. It would save the sines and cosines of the later
  calls. Rows of one matrix share them already.
- **`fftfreq` and `rfftfreq`.** Two names for one question.

## Decisions

| Question | Answer |
|---|---|
| `irfft` without `length`? | an error at compile time. NumPy takes an even one, and an odd signal comes back wrong without a word |
| Fill up or cut the values to a `length`, as NumPy does with `n`? | no: cutting hides lost values |
| An option for threads? | none now |
| Which frequencies without `spectrum`? | those of `fft`, the function with the plain name |
| Lists too, or only matrices? | both, because `std.numbers.series` takes and gives lists |
| Does `convolve` of [SEP-088](088-series-of-measurements.md) use this? | no: its results would lose their exact digits, and one NaN would reach all of them. For a large kernel, multiply the two spectra |

## Not included

- `rfftn` and `irfftn`: `rfft` along one axis and `fftn` along the others give the same.
- An order with frequency 0 in the middle, windows, spectrograms, filters, and cosine transforms.
- `float32` results.

## Revision history

### Update — 2026-12-28

- Recorded the accepted Fourier interface and distinguished the complex element
  prerequisite from the matrix optimization work.
- Set the approval milestone to 2026-12-26. The implementation remains pending.

### Update — 2026-12-30

- A requested `irfft` length has to be positive, and examples show the empty cases.
- A matrix of rank zero is an error also with an empty `axes`.
