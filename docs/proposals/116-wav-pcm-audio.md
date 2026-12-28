---
sep: 116
status: proposed
proposed: 2026-12-27
approved:
implemented:
superseded-by:
---

# WAV Audio Files

> **Status:** proposed. Addresses [#745](https://git.rdenadai.dev/rdenadai/sigil/issues/745).

## Motivation

A recorder may produce unsigned samples, packed 24-bit channels or floating
point data. Passing a WAV file to an analysis routine should require one
decoding step. The caller must know the sample rate, channel order and
precision loss when writing the result.

## Proposed interfaces

Add `std.formats.wav`. `Sound` is a record containing
`samples: Matrix[float64]` and `sample_rate: int32` in frames per second.
Each column is one frame. Mono has shape `[1, frames]`. The samples for
each channel occupy a row in original interleaving order.

- `wav.decode(data: list[byte], max_frames: int64 = 16_777_216) -> Result[Sound, WavError]`
  reads a single little-endian RIFF/WAVE container.
- `wav.encode(sound: Sound, format: Format = Format.Pcm16, max_frames: int64 = 16_777_216) -> Result[list[byte], WavError]`
  returns an independent byte buffer ready for `fs.write_bytes`. Choose
  the destination format explicitly when preserving precision matters.
- `Format` has `Pcm8`, `Pcm16`, `Pcm24`, `Pcm32`, `Ieee32` and `Ieee64`.
  Encoded PCM width counts bits per sample, independent of channel count.

## Complete examples

```sigil
import std.formats.wav as wav

fn main() -> Result[None, wav.WavError]:
    let sound = wav.Sound {
        samples: m![[0.0, -1.0], [0.5, 0.25]],
        sample_rate: 48000
    }
    let data = try wav.encode(sound, format=wav.Format.Pcm24)
    let copy = try wav.decode(data)
    print(copy.samples.shape())  # [2, 2]
    print(copy.sample_rate)      # 48000
    return Ok(None)
```

Frame zero stores left 0 and right 4194304. Frame one stores left
−8388608 and right 2097152. All four samples round-trip exactly.

```sigil
import std.formats.wav as wav

fn main():
    let loud = wav.Sound { samples: m![[1.5]], sample_rate: 8000 }
    print(wav.encode(loud))  # Err, InvalidSample
    match wav.encode(loud, format=wav.Format.Ieee32):
        Ok(data) => print(wav.decode(data))  # sample remains 1.5
        Err(problem) => print(problem)
```

## Semantics

For b-bit PCM let S equal 2 raised to b−1. For 8 bits subtract 128 from
the unsigned byte. Wider inputs use signed two's complement. Divide the
signed integer by S. Encoding accepts finite inputs in [−1, 1]. Multiply
by S, round to nearest with even ties and cap the upper result at S−1.
Add 128 for 8-bit storage. For example +1 becomes 255 at eight bits and
32767 at sixteen. Each decoded PCM value can be written at its original
width exactly. Dither is never implicit.

IEEE formats allow finite values outside the PCM range. Preserve signed
zero. Round to nearest with even ties for float32 and reject overflow to
infinity. Widen float32 exactly on decode. Reject NaN and infinity in
either direction. No resampling, channel mixing or gain adjustment occurs.

Read exactly one `fmt ` before one `data` chunk. Walk other chunks using
unsigned lengths and the extra pad byte after an odd payload. Require
the declared RIFF end to equal the input length. Validate block alignment,
byte rate and whole frames. A present empty data chunk gives a matrix
with zero columns. Accept PCM, IEEE float and extensible headers for
those subtypes with valid bits equal to container width. Require a zero
channel mask or one set bit per channel. The record preserves channel
order only. Encoding drops speaker labels and other ancillary metadata.

Encode mono and stereo using conventional PCM or IEEE headers and more
channels using WAVEFORMATEXTENSIBLE with an unspecified speaker mask.
Write a `fact` frame count for floating formats. Validate any supplied
frame count against `data`. Write zero padding outside chunk payloads.

## Error handling

`WavError` includes a reason, operation, message and optional byte offset.

- `Malformed` covers truncation, bad padding extent, inconsistent lengths,
  impossible rates and duplicate required chunks.
- `Unsupported` covers other recognized encodings, packed valid bits and
  containers such as RF64.
- `InvalidSound` covers an invalid caller shape, rate or nonpositive limit.
- `InvalidSample` identifies the first bad sample in frame then channel order.
- `LimitExceeded` covers the frame cap, arithmetic overflow and impossible
  output lengths. Check field widths including the 16-bit block alignment
  and 32-bit byte rate and RIFF size before reserving output.

A frame limit alone cannot bound a multichannel matrix. Also cap the
expanded samples at 33,554,432 values (256 MiB) per call. Verify this
product before allocating, including when the caller raises `max_frames`.

## Implementation notes

Implement the codec in Sigil with [SEP-085](085-binary-data.md) byte-order
operations. Scan chunk extents first, then allocate one result and unpack
directly into logical channel rows. Explicitly sign-extend 24-bit samples.
For encoding, visit logical coordinates even on strided views and precompute
the exact output length. Do not require a playback library or external codec.

## Performance and memory

For B bytes and N samples, decoding takes O(B + N) time and 8N bytes of
matrix storage plus metadata. Avoid a second full transposed copy. Compare
row-wise and tiled interleaving on 48 kHz, 10-second mono, stereo and
eight-channel fixtures in `tests/benchmarks/`. Report samples per second,
peak RSS and encoded sizes for each width in both compilation modes.

## Alternatives considered

A record per sample width multiplies analysis code paths. A single float64
matrix represents every supported PCM value exactly. Retaining opaque chunks
would require a separate metadata preservation contract.

## Decisions for review

All six formats and multichannel audio are in scope. Confirm the proposed
memory ceiling, default PCM16 output and loss of speaker labels before
acceptance. Channel layout metadata would require extending `Sound`.

## Validation

Cross-read independent files, including extensible float and PCM. Exhaust
8- and 16-bit values and sample endpoints, sign boundaries and rounding
ties for wider widths. Include odd-byte mono data, unknown padded chunks,
empty signals, multichannel impulses, wrong masks, duplicate chunks, invalid
rates and lengths near unsigned overflow. Compare the samples and order
independently of header layout.

## Not included

Live devices, lossy formats, mixer policy and streaming RF64.

## References

- [RIFF structure](https://learn.microsoft.com/en-us/windows/win32/xaudio2/resource-interchange-file-format--riff-)
- [WAVE formats and example files](https://www.mmsp.ece.mcgill.ca/Documents/AudioFormats/WAVE/WAVE.html)
- [SEP-117, Signal Processing and Audio Analysis](117-sampled-audio-analysis.md)
