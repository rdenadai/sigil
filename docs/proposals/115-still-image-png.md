---
sep: 115
status: accepted
proposed: 2026-12-27
approved: 2026-12-29
implemented:
superseded-by:
categories: [media, serialization, numerical-computing]
depends-on: [056, 059, 061, 094]
related: [085, 116]
---

# Image Codecs and Pixel Transforms

> **Status:** accepted. Addresses [#744](https://git.rdenadai.dev/rdenadai/sigil/issues/744).

## Motivation

A thumbnail service accepts images from users, crops them and writes previews.
A numerical program might already have pixels in memory. Both need the same
shape and sample rules. A service also needs bounded decoding, a way to
choose a file format and a clear failure when a conversion would lose alpha.

## Proposed interfaces

Import `std.formats.image` for files and bytes. In these signatures `Pixels`
stands for `Matrix[int32]`. The dimensions are `[height, width, channels]`.
Samples range from 0 through 255. One channel means grayscale, three RGB,
four straight-alpha RGBA. Pixel (0, 0) is at the upper left. Coordinates
are `int64` with x along the width and y along the height.

- `image.read(path: string) -> Result[Pixels, ImageError]`
  recognizes the format from the data even if the filename is misleading.
- `image.write(path: string, pixels: Pixels, quality: Option[int32] = None) -> Result[None, ImageError]`
  selects the format by case-insensitive extension. Encode before attempting
  atomic replacement using `fs.write_bytes(path, data, atomic=true)`. Both path calls use blocking I/O.
- `image.decode(data: list[byte]) -> Result[Pixels, ImageError]`
  applies the same content detection without file I/O.
- `image.encode(pixels: Pixels, format: Format, quality: Option[int32] = None) -> Result[list[byte], ImageError]`
  requires an explicit destination format. JPEG defaults to 90. A supplied
  quality must be in 1 through 100 and the format must be JPEG.

Use `std.numbers.image` for transforms, imported below as `pixel`. Each call
takes `pixels: Pixels` first and returns `Result[Pixels, ImageError]` unless
specified otherwise. The modules re-export the same error type from a shared
Sigil module with no codec dependency.

| Call after the pixels argument | Meaning |
|---|---|
| `crop(x, y, width, height)` | Copy the rectangle with exclusive right and lower bounds. Reject any overrun. |
| `resize(width, height, method: Method = Method.Bilinear)` | Resample with `Nearest`, `Bilinear` or `Bicubic`. |
| `rotate(turns: int32 = 1)` | Rotate clockwise in quarter turns modulo four. |
| `flip(axis: Axis)` | `Horizontal` reverses columns, `Vertical` reverses rows. |
| `convert(color: Color)` | Produce `Gray`, `Rgb` or `Rgba`. |
| `convolve(kernel: Matrix[float64])` | Apply a finite, nonempty, odd-by-odd kernel to each color channel. |
| `blur()` | Apply the outer product of [1,2,1] with itself divided by 16. |
| `sharpen()` | Use 5 at the center, −1 at four axial neighbors and zero elsewhere. |
| `normalize()` | Return `Result[Matrix[float64], ImageError]` by dividing every channel by 255. |

### Shared limits

The compiled application owns a single media policy for each run. Import
`std.formats.media` only where the application sets the policy. All image
and [WAV](116-wav-pcm-audio.md) operations use it automatically, including
calls inside imported packages. There is no configuration argument on
individual operations. This module has no codec dependency.

- `media.config(max_bytes: int64 = 268_435_456, max_pixels: int64 = 16_777_216, max_frames: int64 = 16_777_216) -> Result[None, ConfigError]`
  sets the application limits once. Call it at the start of `main`, before
  media work or starting workers. Omitted parameters keep their defaults.
  Applications happy with the defaults need no setup.
- `max_bytes` limits the expanded numeric payload of each image or sound.
  At the default, two simultaneous operations can each use up to 256 MiB
  for their own result. This is neither a shared allocation pool nor a
  bound on peak process memory. Input bytes, encoded output and codec
  scratch have independent limits.
- `max_pixels` applies to images and `max_frames` to WAV. For an image
  being read, decoded, written, encoded or produced by resize require both
  `width * height <= max_pixels` and
  `width * height * channels * 4 <= max_bytes`. Apply the same bounds to
  other pixel transform results using their actual element width, including
  eight bytes for normalized float64 samples. These limits do not change
  general matrix arithmetic. All products remain checked.

### Lifetime and isolation

The entry point in the main runtime owns initialization. A successful
configuration freezes all three limits together. If no call was made,
the first image or WAV operation freezes the defaults before any work,
even if that operation subsequently fails. Importing a module alone
does not freeze anything. Libraries should leave initialization to the
application. Calling `config` changes runtime state and is unavailable
in pure functions and at compile time.

`ConfigError` has a typed reason and a message. A worker attempting to
configure returns `NotOwner`. A second or late call by the owner returns
`AlreadyConfigured`, even with identical arguments. Before publication,
a nonpositive value returns `InvalidLimit` naming the parameter and
leaves the policy unset so the application can retry.

Tasks, threads and [worker isolates](045-workers-and-isolates.md) of the
same application observe the same policy. Coordinate initialization
and first use as one atomic decision in the application runtime. If a
worker uses media first, it may freeze the defaults. Readers see either
the complete defaults or the complete configured values. Copy three
integers into each isolate as needed after publication. Never share
a Sigil heap object across isolates or cache defaults per module.

Each fresh launch starts unset, including another instance of the same
executable. A separately launched child program initializes its own
policy. No user profile, registry, configuration file, machine-wide
service or compiler setting is modified. The policy ends with the
application. There is no public reset or per-call override.

## Complete examples

```sigil
import std.formats.image as image
import std.formats.media as media
import std.numbers.image as pixel

fn main() -> Result[None, Error]:
    try media.config(max_pixels=32_000_000, max_bytes=536_870_912)
    let source = try image.read('photo.png')
    let preview = try pixel.resize(source, width=320, height=180)
    let rgb = try pixel.convert(preview, pixel.Color.Rgb)
    return image.write('small.jpg', rgb, quality=Some(85))
```

This run allows 512 MiB per expanded image or sound. WAV keeps the
default frame ceiling, including in modules that never import media.
The destination is 320 by 180 even if this changes the aspect ratio.
If any resized pixel has nonopaque alpha, conversion fails before writing.

```sigil
import std.numbers.image as pixel

fn main() -> Result[None, Error]:
    try rotate_gray()
    return Ok(None)

fn rotate_gray() -> Result[None, pixel.ImageError]:
    let row: Matrix[int32] = m![[[255, 0, 0], [0, 128, 255]]]
    let gray = try pixel.convert(row, pixel.Color.Gray)
    print(try pixel.rotate(gray))  # [[[76]], [[104]]]
    return Ok(None)
```

## Semantics

The first delivery includes PNG and JPEG. The following rows define the
remaining scope of the same proposal. Unsupported modes return an error.

| Format and extensions | Supported subset |
|---|---|
| `Png` .png | Non-interlaced 8-bit gray, RGB and RGBA. Check chunk structure and CRCs. Reject palettes, color keys, gray-alpha and animation. |
| `Jpeg` .jpg .jpeg | 8-bit baseline gray or three-component color converted to RGB. Reject CMYK and alpha. Encoding is lossy. |
| `Webp` .webp | One lossless RGB or RGBA image. Preserve transparent pixel colors. |
| `Bmp` .bmp | Uncompressed 24-bit BGR, normalize scanline orientation and row padding. |
| `Ppm` .ppm and `Pgm` .pgm | Binary P6 RGB and P5 gray, maximum value 255. |

Ignore optional profiles and orientation tags. Operate on stored values with
no automatic gamma correction. Require a supported channel count on encode.
Converting gray to RGB duplicates the sample. Adding alpha sets it to 255.
Dropping alpha requires all alpha values to equal 255. Gray conversion
uses `floor((299*R + 587*G + 114*B + 500) / 1000)`.

Resize maps destination coordinate i to `(i + 0.5) * source / target - 0.5`.
Nearest rounds ties toward the larger index. Linear interpolation is separable.
Bicubic uses Keys cubic convolution with a = −0.5. Clamp edge coordinates.
Interpolate RGBA with premultiplied colors, then unpremultiply, using black
at zero alpha. Nearest copies all channels verbatim. Convolution reverses
both kernel axes, replicates border samples and leaves alpha unchanged.
Round computed colors to nearest with even ties and saturate to 0 through 255.
Every result owns independent storage in logical row-major order, including
identity operations on views.

## Error handling

`ImageError` carries a stable reason, operation and message, retaining the
original `IoError` on file failures. Distinguish `InvalidShape`, `InvalidSample`,
`InvalidOption`, `OutOfBounds`, `UnsupportedAlpha`, `Malformed`, `Unsupported`,
`LimitExceeded`, `CodecUnavailable`, `NumericalFailure` and `Io`.
Validate options first, then
headers or shape, then samples. Reject nonpositive dimensions. Configuration errors belong to `media.config`.
Check products for pixels, expanded bytes and row strides before allocation.
A pixel limit bounds the two spatial axes. Impose separate documented budgets
on compressed input, output and codec scratch storage before accepting each
backend. Reject oversized metadata without decompressing it.

### Optional codecs and diagnostics

Propose a narrow exception to [SEP-094](094-native-dependencies.md) for
dynamically loaded image codecs. Keep one generic interface. A build that
uses image file or byte operations checks available codec providers and
warns once per missing or incompatible provider. Use SEP-094 discovery
and installation hints. The warning does not change a successful exit
status. An unused import, transforms alone, WAV alone and `--check` never
probe these providers. Required native dependencies retain SEP-094 errors.

```text
Warning: std.formats.image cannot find libpng for PNG.
PNG operations may fail at run time. Other available formats still work.
```

The runtime recognizes the signature, requested format or extension in
Sigil before resolving that provider. Unknown formats return `Unsupported`.
For a recognized format whose provider is absent, incompatible or fails
to load, return `Err(ImageError)` with `reason = CodecUnavailable`, the
operation and a typed detail carrying `format: Format`, `provider: string`
and `cause: CodecFailure` (`Missing`, `Incompatible` or `LoadFailed`).
Supply an actionable message. For example, decoding a PNG without libpng
should produce the following message when the caller prints the error.

```text
image.decode could not load the PNG codec (libpng).
Install a compatible PNG provider on this machine and retry.
```

The library prints nothing on failure. Preserve file errors before format
recognition. Once recognized, resolve the codec before parsing its payload.
Malformed data with an available provider remains `Malformed`. A failed
write leaves the destination untouched. Never silently change formats.

## Implementation notes

Keep dispatch, transforms and BMP and portable map codecs in Sigil.
Prototype isolated runtime adapters for libpng, libjpeg-turbo and libwebp.
Build the executable without mandatory links to these providers, including
transitive startup links. The adapter boundary must build even without the
provider development files. Package separately built adapters where ABI
headers are necessary. Resolve only trusted installed adapters by fixed
provider identity, independent of user filenames. Check ABI and required
symbols before dispatch. Synchronize first use and retain loaded handles
through active calls. Release scratch buffers on every exit. A build-time
probe is advisory since the program can run on another host.

## Performance and memory

For P pixels and C channels, direct transforms use O(PC) time and output.
An H by W kernel costs O(PCHW). A 4096 by 4096 RGBA int32 output alone
uses 256 MiB. Measure peak RSS including source, destination and codec copies.
Compare 256², 1080p and 4K inputs in normal and optimized builds under
`tests/benchmarks/`. Report megapixels per second and encoded byte counts
separately for decoding, resizing and writing.

## Alternatives considered

Passing a config through each layer would let packages accidentally ignore
the application policy. Freezing once gives concurrent callers stable limits
without requiring global state outside the running application.

Per-codec public functions duplicate the common path and error rules.
A packed native image would require an explicit copy before matrix arithmetic.
Keeping [SEP-059](059-numeric-matrices.md) storage makes that cost visible.

## Decisions

The accepted scope includes the format subsets above, JPEG quality 90
by default, clockwise quarter turns and the shared application limits.
The default limits admit a 4096 × 4096 RGBA image at exactly 256 MiB
of int32 samples. One extra column exceeds both limits. Backend-specific
input, output and scratch budgets still require validation.

## Validation

Use independent readers and writers. Compare lossless samples exactly and
measure JPEG error against fixed fixtures. Include one-pixel axes, strided
views, asymmetric kernels, half-pixel ties, transparent borders, corrupt
checksums, oversized headers, truncated rows and missing libraries. Ensure a
failed encode leaves an existing file intact.

Build with and without each optional provider. Check warning counts and
run both binaries on hosts with the opposite availability. Verify success
after installing a missing provider without rebuilding. Inject an ABI
mismatch, a missing symbol and concurrent first use. Check typed errors,
absence of library stderr and continued success of unrelated formats.
Exercise both bounds exactly and one unit over, invalid setup followed by
a valid retry, late and repeated configuration, and overflow with raised
limits. Configure once in the entry point and check the same boundaries
through an imported image helper, WAV, Tasks and workers. Race publication
against first use and reject mixed policies. Launch the same executable
twice concurrently with different policies, then launch it again without
configuration and verify that only the defaults apply.

## Not included

Animation, color management, arbitrary drawing and computer vision models.

## References

- [PNG specification](https://www.w3.org/TR/png-3/)
- [Netpbm PPM](https://netpbm.sourceforge.net/doc/ppm.html)
- [WebP container](https://developers.google.com/speed/webp/docs/riff_container)

## Revision history

### Update — 2026-12-28

- Expanded the image API to multiple formats and independent pixel operations.
- Made unavailable optional codecs a build warning and a typed runtime error for the
  requested format.
- Replaced per-call limits with one application policy shared with WAV. A fresh
  application launch starts with independent defaults.
- Indexed the proposal under `media`, `serialization`, `numerical-computing` and
  recorded prerequisites for implementation planning.
- Kept domain errors in example helpers and propagated them through
  `Result[None, Error]` in `main` to use a supported entry point.

### Update — 2026-12-29

- Recorded design approval in [PR #752](https://git.rdenadai.dev/rdenadai/sigil/pulls/752).
  Implementation and validation are pending.
