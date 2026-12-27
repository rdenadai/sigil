---
sep: 117
status: proposed
proposed: 2026-12-27
approved:
implemented:
superseded-by:
---

# Sampled Audio Analysis

> **Status:** proposed. Addresses [#746](https://git.rdenadai.dev/rdenadai/sigil/issues/746).

## Motivation

Audio programs need channel-wise levels and short-time spectra from
sample matrices. Build these operations over the public
[Fourier transform API](096-fourier-transforms.md) and
[complex matrices](095-complex-numbers-as-elements.md). The WAV codec is
independent. Samples from any source may use the same shape convention.

## Proposed interfaces

Add `std.numbers.audio`. Inputs have shape `[channels, frames]`,
with time on axis 1, including for a mono signal.

- `audio.rms(samples: Matrix[float64]) -> Result[Matrix[float64], AudioError]`
  computes one root-mean-square value per channel and returns
  `[channels, 1]`. It takes neither a sample rate nor an FFT dependency.
- `audio.stft(samples: Matrix[float64], sample_rate: int32, fft_size: int64, hop: int64, window: Window = Window.Sine) -> Result[Spectrum, AudioError]`
  computes a one-sided short-time Fourier transform per channel.
  `Window` has `Sine` and `Rectangular` values.
- `audio.istft(spectrum: Spectrum) -> Result[Matrix[float64], AudioError]`
  reconstructs the original frame count per channel.
- `Spectrum` is an opaque value with read-only accessors
  `bins() -> Matrix[complex]`, `sample_rate() -> int32`,
  `fft_size() -> int64`, `hop() -> int64`, and
  `frames() -> int64`. Here `frames()` is the original sample
  count per channel. An accessed matrix must not allow mutating
  the internal bins.

```sigil
import std.numbers.audio as audio

fn main():
    let samples = m![[0.0, 1.0, 0.0, -1.0, 0.0]]
    print(audio.rms(samples))
    match audio.stft(samples, sample_rate=8000, fft_size=4, hop=2):
        Ok(spectrum) => print(audio.istft(spectrum))
        Err(problem) => print(problem)
```

## Semantics

RMS uses scaled accumulation so finite inputs near the limits of
float64 do not overflow or underflow merely because a squared
intermediate would. All-zero channels return zero. All operations use
logical axis order for noncontiguous views. RMS and STFT reject empty
channels or a zero-frame signal and non-finite samples. Analysis
accepts finite samples regardless of the PCM range and retains their
scale. A non-finite computed result reports `NumericalFailure`.

STFT requires a positive sample rate, `fft_size >= 2`, and
`1 <= hop <= fft_size`. For `T` original samples, create
`1 + ceil(max(0, T - fft_size) / hop)` windows. Window `k` starts at
`k * hop` and always covers `fft_size` positions. Positions after
the source are zero-padded. The rectangular window has weight 1.
The sine window has weight `sin(pi * (i + 0.5) / fft_size)` at
position `i`. Both have nonzero end weights, including for short
signals. The result shape is `[channels, windows, floor(fft_size / 2) + 1]`.
Bin `b` is at `b * sample_rate / fft_size` hertz.

Use the public `fft.rfft` and `fft.irfft` with the FFT size specified
even for odd sizes. For inversion multiply each time-domain window
by the same weights, overlap-add contributions, and divide position
by position by the sum of squared weights. Trim to the original
frame count. The reconstructed output stays in float64 without
PCM conversion or clipping. Check the output and intermediate shape
products before allocation. `AudioError` distinguishes `InvalidShape`,
`InvalidSample`, `InvalidConfig`, `LimitExceeded`, and
`NumericalFailure`. A missing FFT dependency uses the compiler's
[external dependency diagnostics](094-native-dependencies.md).
Splitting FFT entry points from RMS must let an RMS-only application
build without a spectral backend.

## Validation and scope

Use synthetic silence, impulses and bin-aligned sinusoids. Check
scaling and bins against an independent direct transform, then compare
reconstructions for short inputs, odd and even sizes, non-overlapped
and overlapping windows, and multichannel signals. Include a declared
float64 tolerance and record peak memory. Expose magnitude via the
existing complex matrix operations. Review editable spectra,
resampling, filters, Mel/MFCC, playback and realtime work separately.

## References

- [SEP-116, WAV PCM Audio Files](116-wav-pcm-audio.md) defines the same sample axes.
- [#681, SEP decision reconciliation](https://git.rdenadai.dev/rdenadai/sigil/issues/681) tracks the status of the Fourier and complex-number contracts. This proposal leaves backend selection to the Fourier implementation.
