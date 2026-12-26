---
sep: 096
status: proposed
proposed: 2026-12-26
approved:
implemented:
superseded-by:
---

# Fourier Transforms

> **Status:** proposed. Answers [#665](https://git.rdenadai.dev/rdenadai/sigil/issues/665). Needs
> SEP-095 (`complex` as an element) and [SEP-094](094-native-dependencies.md) (native libraries).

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
factors is faster: on one computer 65536 values took about 1 ms, and 65537, a prime, about 12 ms. To
fill up a signal, use `matrix.concatenate([m, matrix.zeros([n])], 0)`.

### When it does not fit

No function returns a `Result`. Whether a transform exists depends on the shapes and never on the
numbers, so a wrong call is a mistake in the program and ends it, as in `matmul`.

| Case | What happens |
|---|---|
| no values along the axis | ends the program |
| another axis of length 0 | an empty matrix, as for `sum` |
| a matrix of rank zero, an axis that does not exist, the same axis twice in `axes` | ends the program |
| `axes` is an empty list | the values as they are, as complex numbers |
| `irfft` with a spectrum that is not `length // 2 + 1` long | ends the program |
| `frequencies` with a `length` below 1, or a `step` that is not finite and above 0 | ends the program |
| a NaN or an infinity | no error. The numbers of its row have no meaning then, and are NaN or infinite |
| no memory | ends the program, as for every matrix |
| FFTW is not installed | the build ends with the message of SEP-094 |

```text
Runtime error: fft.irfft: length 6 needs 4 numbers along axis 0, and the shape is [3]
  --> filter.sl:9:11
```

### How exact

The error is some units in the last digit, and grows slowly with the length. Compare with
`matrix.isclose`, and give it an `atol`: beside large numbers, a zero comes out as `1e-14`. The last
digits can differ between computers and between versions of the library.

## FFTW and its license

The transforms come from FFTW 3, a library of the system. No function, type, or message at run time
names it, so another library can replace it without a change in a program.

- The compiler and the standard library stay under the MIT license. FFTW is not part of either of
  them.
- Only a program that imports `std.numbers.fft` is linked with it, directly or through a package.
- FFTW is under the GPL, version 2 or later, or a commercial license. Who gives such a program to
  others has to respect the GPL for the whole program, or buy the commercial license. To run it
  oneself asks for nothing.
- The page of the module starts with these points, and the table of libraries of SEP-094 names the
  license. A package that imports the module passes the duty on, so its own page should say so.

This is how we read the license, and no legal advice.

FFTW gets one entry in the table of SEP-094: the feature `std.numbers.fft`, FFTW 3.3, `fftw3` for
`pkg-config`, `fftw3.h`, the library `fftw3` with `fftw_plan_guru64_dft`, the packages
`libfftw3-dev`, `fftw-devel`, and `fftw`, and the page of the module.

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

- C in the runtime calls the double precision part of FFTW, with its interface for any number of axes
  and distances (`guru64`). It reads an axis in place, wherever it is, so there are no copies for
  other axes than the last. A multidimensional way back to real values overwrites its input in FFTW,
  so `irfft` works on a copy.
- Each call makes a plan with `FFTW_ESTIMATE`, uses it for all rows, and frees it. The same call then
  computes the same way each time.
- Only the execution of a plan is safe in several threads, and workers are threads. One lock of the
  runtime covers making and freeing plans. Transforms of several workers run at the same time.
- Cost of a plan, measured with FFTW 3.3.10: 6 to 14 microseconds for lengths of 8 to 1024, where the
  transform takes 1 to 5; 0.1 to 0.2 ms for 65536, where it takes 0.5 to 1. For a prime of about a
  million, plan and transform take 0.14 s each. Many short signals belong in the rows of one matrix.
- FFTW 3.3.10 computes with one thread here. A program that waits for others gives a long transform to
  a worker.
- Tests: an impulse, constants, and waves with known spectra; every length from 1 to 64 and some larger
  primes against the plain sum of the definition; every axis of three; both ways back; two workers at
  once; and ASan. The transform of the example was checked with the plain sum.

## Alternatives considered

- **A transform of our own**, or PocketFFT, which NumPy uses and has a BSD license. No GPL, and slower
  for large sizes. It can come later behind the same functions.
- **An option for the size of the results**, as `norm` in NumPy. One multiplication does the same, and
  is easier to read.
- **An object for a plan**, that a program makes once. It saves some microseconds for each call. Plans
  that the runtime keeps would do it without a new name, when a measurement asks for it.
- **`fftfreq` and `rfftfreq`.** Two names for one question.

## Decisions

| Question | Recommendation |
|---|---|
| `irfft` without `length`? | an error at compile time. NumPy takes an even one, and an odd signal comes back wrong without a word |
| Fill up or cut the values to a `length`, as NumPy does with `n`? | no: cutting hides lost values |
| Options for the effort of a plan and for threads? | none now |
| Which frequencies without `spectrum`? | those of `fft`, the function with the plain name |
| Lists too, or only matrices? | both, because `std.numbers.series` takes and gives lists |
| Does `convolve` of [SEP-088](088-series-of-measurements.md) use this? | no: a program with `std.numbers.series` would then need FFTW, and its license. For a large kernel, multiply the two spectra |

## Decisions for review

| Question | Recommendation |
|---|---|
| The page says plainly that the GPL then covers the whole program. Should `sigil build` say it too, each time? | no: the page and the message for a missing library do. A line in every build is soon not read |

## Not included

- `rfftn` and `irfftn`: `rfft` along one axis and `fftn` along the others give the same.
- An order with frequency 0 in the middle, windows, spectrograms, filters, and cosine transforms.
- `float32` results, which would need a second library and half of the memory.
