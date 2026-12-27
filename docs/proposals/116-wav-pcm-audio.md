---
sep: 116
status: proposed
proposed: 2026-12-27
approved:
implemented:
superseded-by:
---

# WAV PCM Audio Files

> **Status:** proposed. Addresses [#745](https://git.rdenadai.dev/rdenadai/sigil/issues/745).

## Motivation

Read and write simple audio files with an explicit sample rate and one
matrix representation. Use the existing [binary data
interfaces](085-binary-data.md) for byte order and checked reads.
Audio analysis can consume the same samples independently.

## Proposed interfaces

Add `std.formats.wav`. Its `Sound` record has
`samples: Matrix[float64]` and `sample_rate: int32`. Samples always have
shape `[channels, frames]`, including `[1, frames]` for mono.

- `wav.decode(data: bytes, max_frames: int64 = 16_777_216) -> Result[Sound, WavError]`
  reads signed 16-bit uncompressed PCM from RIFF/WAVE.
- `wav.encode(sound: Sound, max_frames: int64 = 16_777_216) -> Result[bytes, WavError]`
  writes the same subset.

The byte interfaces compose with regular file operations. The same
frame limit applies per file regardless of the channel count.

```sigil
import std.formats.wav as wav

fn main():
    let silence = wav.Sound(samples=m![[0.0, 0.0]], sample_rate=48000)
    match wav.encode(silence):
        Ok(data) => print(wav.decode(data))
        Err(problem) => print(problem)
```

## Semantics

Support little-endian RIFF/WAVE with one 16-byte PCM `fmt ` chunk before
one `data` chunk. Accept one or two channels and a positive sample rate
representable in `int32` with valid header arithmetic. Stereo interleaves
left, right on disk and uses that row order in memory. Frames are complete
channel pairs for stereo. A present, zero-byte data chunk yields
`[channels, 0]`. Skip unknown chunks inside the RIFF container using the
declared chunk length and one pad byte after odd-sized payloads.

Decode a signed sample `v` as `v / 32768.0`. Encode a finite sample
in `[-1.0, 1.0]` by rounding `sample * 32768.0` to the nearest
integer with ties to even, then saturating the upper endpoint to
32767. For all other out-of-range values and non-finite samples, return
`InvalidSample`. Every decoded PCM value encodes back exactly. Decode
and encode use logical axes even when the encoder accepts strided matrices.

Check chunk ends, padding, frame alignment, byte rate, block alignment,
and RIFF length with checked arithmetic before allocation. Return
`Malformed` for truncated or structurally inconsistent files,
`Unsupported` for other recognized encodings or channel layouts,
`LimitExceeded` for an excessive output size, and `InvalidSound`
for invalid caller-provided shape, sample rate, or limit. Files with
bytes after their declared RIFF extent are malformed. The encoder
writes one canonical file header with no optional chunks.

## Validation and scope

Use independent fixtures covering silence, PCM endpoints, empty data,
mono and stereo assertions, odd-sized ancillary chunks, invalid rates,
truncated headers and data, inconsistent lengths, and size limits.
Check quantization ties and deterministic decode/encode combinations.
Measure throughput and peak memory with comparable sample rates and
frames. Additional bit depths, floating-point WAVE, multichannel layouts,
lossy codecs, live input, and hardware require separate proposals.

## References

- [RIFF file format](https://learn.microsoft.com/en-us/windows/win32/xaudio2/resource-interchange-file-format--riff-)
- [SEP-117, Sampled Audio Analysis](117-sampled-audio-analysis.md)
