---
sep: 117
status: accepted
proposed: 2026-12-27
approved: 2026-12-29
implemented:
superseded-by:
categories: [numerical-computing, media]
depends-on: [059, 095, 096]
related: [088, 116]
---

# Signal Processing and Audio Analysis

> **Status:** accepted. Addresses [#746](https://git.rdenadai.dev/rdenadai/sigil/issues/746).

## Motivation

A sensor trace and a sound recording both need filters, spectra and peak
locations. Put the shared numerical work in `std.numbers.signal` and the
sample-rate-aware conveniences in `std.numbers.audio`. Inputs need no
file header or playback device. [SEP-116](116-wav-pcm-audio.md) supplies
compatible samples.

## Proposed interfaces

In these signatures `Samples` means `Matrix[float64]` with nonempty shape
`[channels, frames]`, including one row for mono. Process channels independently.
Each function returns `Result[T, SignalError]` with T listed below. Both
modules export the same error. Lengths and positions are `int64`, rates in
hertz are `int32`. All calls are synchronous numerical operations.

### Shared signal processing

| Call in `signal` | Success value |
|---|---|
| `rms(samples: Samples)` | `Samples` with one column of root-mean-square levels |
| `window(kind: Window, size: int64, beta: float64 = 8.6)` | `list[float64]` of symmetric weights. Beta controls Kaiser only. |
| `stft(samples: Samples, fft_size: int64, hop: int64, window: Window = Window.Sine, center: bool = true)` | Opaque `Spectrum` holding complex bins and reconstruction metadata |
| `istft(spectrum: Spectrum)` | `Samples` truncated to the original frame count |
| `spectrogram(spectrum: Spectrum)` | `Matrix[float64]` of magnitudes with the same axes as bins |
| `power(spectrum: Spectrum)` | `Matrix[float64]` of squared magnitudes, unnormalized |
| `convolve(samples: Samples, kernel: list[float64])` | Full linear convolution with T + K − 1 columns |
| `fir(samples: Samples, taps: list[float64])` | First T columns of convolution, with zero initial state |
| `iir(samples: Samples, b: list[float64], a: list[float64])` | T output columns using numerator b and denominator a |
| `autocorrelation(samples: Samples, max_lag: int64)` | One row per channel with lags 0 through max_lag |
| `peaks(samples: Samples, minimum: Option[float64] = None)` | `list[list[int64]]` of ascending frame indices per channel |
| `resample(samples: Samples, source_rate: int32, target_rate: int32)` | `Samples` sampled at the requested rate |

`Spectrum` exposes `bins() -> Matrix[complex]`, `fft_size() -> int64`,
`hop() -> int64`, `window() -> Window`, `center() -> bool` and `frames() -> int64`. Bins
returned to the caller cannot mutate the stored values. The original
frame count tells inversion how many padded samples to discard.

### Audio units

- `audio.frequencies(sample_rate: int32, fft_size: int64)` returns
  `list[float64]` of one-sided bin centers in hertz.
- `audio.db(amplitude: float64, reference: float64 = 1.0)` returns
  `float64` equal to 20 log10(amplitude/reference). Require nonnegative
  amplitude and positive reference. Silence gives negative infinity.
- `audio.amplitude(db: float64, reference: float64 = 1.0)` returns
  `float64` equal to reference times 10 raised to db/20. Negative infinity
  maps to zero. Reject other nonfinite values and nonpositive references.

## Complete examples

```sigil
import std.numbers.audio as audio
import std.numbers.signal as signal

fn main() -> Result[None, Error]:
    try analyze_tone()
    return Ok(None)

fn analyze_tone() -> Result[None, signal.SignalError]:
    let samples = m![[0.0, 1.0, 0.0, -1.0]]
    let spectrum = try signal.stft(samples, fft_size=4, hop=2, window=signal.Window.Rectangular, center=false)
    print(try audio.frequencies(8000, 4))  # [0, 2000, 4000]
    print(try signal.power(spectrum))      # about [[[0, 4, 0]]]
    print(try signal.istft(spectrum))      # about [[0, 1, 0, -1]]
    return Ok(None)
```

```sigil
import std.numbers.signal as signal

fn main() -> Result[None, Error]:
    try analyze_trace()
    return Ok(None)

fn analyze_trace() -> Result[None, signal.SignalError]:
    let trace = m![[0.0, 2.0, 0.0, 1.0, 0.0]]
    let spectrum = try signal.stft(trace, fft_size=4, hop=2, window=signal.Window.Hann)
    print(try signal.istft(spectrum))         # about [[0, 2, 0, 1, 0]]
    print(try signal.peaks(trace))            # [[1, 3]]
    print(try signal.fir(trace, [0.5, 0.5]))  # [[0, 1, 1, 0.5, 0.5]]
    return Ok(None)
```

## Semantics

For N = fft_size ≥ 2 and 1 ≤ hop ≤ N, let P be floor(N/2) when
`center=true` and zero otherwise. Extend the T original frames with P
zeros at both ends. Window k starts at original coordinate `k * hop - P`.
With centering, index P is the sample at original coordinate `k * hop`.
Use `1 + ceil(max(0,T + 2P − N)/hop)` windows and append just enough
additional zeros on the right to complete the last window. Validate
the padded length and all shape products with checked arithmetic.
With T = 5, N = 4 and hop = 2, centered starts are −2, 0, 2 and 4.
Without centering the starts are 0 and 2. No left padding is then used.
Bins have shape
`[channels, windows, floor(N/2)+1]`. Frequency b is b times sample_rate/N.
Use [SEP-096](096-fourier-transforms.md) `rfft` on exactly N weighted
values and `irfft(length=N)` on their spectrum. Forward sums are unscaled.
Inversion weights each reconstructed window again, adds overlapping values
and divides each original position by its sum of squared weights. Retain
only padded indices [P, P + T), using the stored centering choice. Never
require coverage of discarded padding. Do not
clip output to the PCM range.

`Window.Rectangular` gives ones and `Sine` gives sin(π(i+0.5)/N).
For θ = 2πi/(N−1), `Hann` gives 0.5−0.5 cos θ, `Hamming` gives
0.54−0.46 cos θ, and `Blackman` gives 0.42−0.5 cos θ+0.08 cos 2θ.
`Kaiser` uses I₀(β√(1−x²))/I₀(β) with x = 2i/(N−1)−1 and finite β ≥ 0.
Pin mathematical zero endpoints exactly. Analysis permits zero endpoints.
Inversion returns `UncoveredSample` if any source position has zero squared
weight, including the first sample of an unpadded Hann analysis.
Centering permits Hann reconstruction with even N ≥ 4 and half overlap.
It cannot fix an interior gap at hop N. This check applies even if the
original value was zero. Use Sine when all hop sizes must be invertible.

Convolution uses zero extension. For IIR compute the weighted sum of current
and past inputs minus the weighted sum of past outputs starting at a[1],
then divide by nonzero a[0]. Coefficients must be finite and nonempty.
Past values initially equal zero. Autocorrelation at lag k sums x[i]x[i+k]
over valid pairs, without centering or scaling. Require 0 ≤ max_lag < T.
Peaks have strictly lower immediate neighbors on both sides. For a plateau
choose its lower middle index. Exclude boundary runs. Minimum is inclusive.

Resampling uses positive rates and `ceil(T * target_rate / source_rate)`
frames. Align sample zero, extend with zeros, filter before decimation and
compensate the filter delay. Equal rates copy the input. Return independent
matrices in logical order for all transforms.

## Error handling

Report `InvalidShape` for invalid axes or empty samples, `InvalidSample`
for nonfinite inputs, `InvalidConfig` for invalid parameters, `LimitExceeded`
for shape or index arithmetic overflow, and `NumericalFailure` for unexpected
nonfinite results. Include operation and offending channel or position when
available. Validate shapes and window configuration before invoking FFT.
Ordinary allocation failure follows the matrix runtime.

## Implementation notes

Implement the kernels in Sigil. Use scaled accumulation for RMS and a
polyphase low-pass FIR for rate conversion after reducing the rate ratio.
Prototype a symmetric Kaiser filter with β = 8.6 and 20 times the larger
reduced factor plus one taps. Bound work for extreme ratios before
committing to this design. Reuse the public FFT and
[complex matrix](095-complex-numbers-as-elements.md) contracts. This SEP
selects no external FFT library. RMS and filters need no spectral backend.

## Performance and memory

For C channels and W windows, target O(CWN log N) transform time with
O(N) reused scratch plus output, excluding any FFT workspace. Direct
filtering costs O(CTK) for K coefficients. Compare direct and FFT
convolution across kernel lengths before selecting a crossover. In
`tests/benchmarks/` measure frames per second, maximum RSS, and error
separately for mono and eight-channel data, odd and even lengths and
44.1 ↔ 48 kHz conversion, with and without optimization.

## Alternatives considered

An audio-only namespace forces sensor applications to adopt audio units.
An editable spectrum allows inconsistent dimensions and reconstruction
metadata. Start with immutable spectra and independent bin copies.

## Decisions

The accepted scope includes filtering, peaks, spectra and conversion.
Power remains distinct from spectral density. Before shipping the
resampler, measure passband and attenuation and set a resource cap for
extreme ratios. The prototype filter is a candidate for that evaluation.

## Validation

Compare against direct DFT sums, impulse responses and hand-computed lag
products. For unit-scale signals up to N = 1024 and Sine with half overlap,
target absolute reconstruction error ≤ 1e−10. Repeat with centered Hann
and Blackman at even N ≥ 4 and half overlap. Verify the first and last
impulses and exact output length in both modes. Require `UncoveredSample`
for uncentered Hann and centered Hann with interior gaps. Include silence, odd sizes,
short signals, zero-weight boundaries, large finite RMS, unstable filters,
plateaus and strided views. Measure alias rejection with a tone above the
new Nyquist frequency and test impulse alignment after rate conversion.

## Not included

Playback, real-time scheduling, editable spectra and learned features.

## References

- [SciPy polyphase resampling](https://docs.scipy.org/doc/scipy/reference/generated/scipy.signal.resample_poly.html)
- [SEP decision reconciliation, #681](https://git.rdenadai.dev/rdenadai/sigil/issues/681)

## Revision history

### Update — 2026-12-28

- Separated general signal processing from audio units and reused the public FFT
  interface.
- Made centering the default for STFT so overlapping Hann windows can cover the first
  sample. Inversion still checks for uncovered positions.
- Indexed the proposal under `numerical-computing`, `media` and recorded prerequisites
  for implementation planning.
- Kept domain errors in example helpers and propagated them through
  `Result[None, Error]` in `main` to use a supported entry point.

### Update — 2026-12-29

- Recorded design approval in [PR #752](https://git.rdenadai.dev/rdenadai/sigil/pulls/752).
  Implementation and validation are pending.
