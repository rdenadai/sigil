---
sep: 115
status: proposed
proposed: 2026-12-27
approved:
implemented:
superseded-by:
---

# PNG Images and Pixel Transforms

> **Status:** proposed. Addresses [#744](https://git.rdenadai.dev/rdenadai/sigil/issues/744).

## Motivation

Programs often need a small, inspectable pixel buffer for previews and data
processing. [SEP-059](059-numeric-matrices.md) supplies that representation. Separate
file encoding from numerical operations so callers can crop a matrix without
linking a codec or reading a file.

## Proposed interfaces

Use `Matrix[int32]` with shape `[height, width, channels]`. Each channel is in
`0..255`. One channel denotes grayscale, three denote RGB, and four denote
RGBA with straight alpha. The origin is the top-left corner.

- `png.decode(data: bytes, max_pixels: int64 = 16_777_216) -> Result[Matrix[int32], PngError]`
  decodes one image. The limit counts pixels across the two spatial axes.
- `png.encode(pixels: Matrix[int32], max_pixels: int64 = 16_777_216) -> Result[bytes, PngError]`
  emits an 8-bit PNG in the model implied by the channel count.
- `image.crop(pixels: Matrix[int32], x: int64, y: int64, width: int64, height: int64) -> Result[Matrix[int32], ImageError]`
  extracts a rectangle with a top-left origin and an exclusive right and bottom edge.
- `image.resize_nearest(pixels: Matrix[int32], width: int64, height: int64, max_pixels: int64 = 16_777_216) -> Result[Matrix[int32], ImageError]`
  resizes spatial axes and preserves channels.
- `image.grayscale(pixels: Matrix[int32]) -> Result[Matrix[int32], ImageError]`
  maps grayscale, RGB, or opaque RGBA to one channel.

Place the codec in `std.formats.png` and the transforms in
`std.numbers.image`. Byte interfaces compose with existing file I/O. This
first version proposes one codec and one resizing method.

```sigil
import std.formats.png as png
import std.numbers.image as image

fn main():
    let pixels: Matrix[int32] = m![[[255, 0, 0], [0, 128, 255]]]
    match image.resize_nearest(pixels, width=4, height=2):
        Ok(preview) => print(png.encode(preview))
        Err(problem) => print(problem)
```

## Semantics

Decode non-interlaced grayscale, RGB, and RGBA PNGs with exactly eight bits
per channel. Report `Malformed`, `Unsupported`, or `LimitExceeded` for bad
input, out-of-scope formats, and excessive image size, respectively.
Reject palette images, grayscale with alpha, `tRNS`, and animated PNG in
this version so transparency and frame selection stay explicit. Validate
required structure and CRCs. The returned values are stored sample values.
Ignore optional color-profile and orientation metadata and preserve file
row order. Encoding accepts only valid shape and sample range and uses the
same logical row order for contiguous matrices and strided views.

Before allocating, check positive dimensions, checked products for pixels,
row bytes and the expanded matrix, and the product against platform size
limits. Require a positive `max_pixels`. Configure the codec to bound
ancillary allocations as well as the decoded raster. A supported native
codec such as libpng follows [SEP-094](094-native-dependencies.md) and
needs standard build diagnostics and dependency documentation. The
numerical module must build independently.

Transforms accept positive dimensions and report `InvalidShape`,
`InvalidSample`, `OutOfBounds`, or `LimitExceeded` as applicable. They return
independent matrices in logical row-major order. Crop rejects rectangles
outside the source. Nearest sampling maps each destination coordinate
`i` to `floor(i * input_size / output_size)` independently per axis using
overflow-safe arithmetic. Grayscale computes
`floor((299*R + 587*G + 114*B + 500) / 1000)` over stored samples.
RGBA conversion reports `UnsupportedAlpha` if any alpha differs from
255 so callers explicitly choose how to composite transparent pixels.

## Validation and scope

Use independently generated PNGs for each color model, exact pixel
round trips, dimensions of one and odd sizes, alpha preservation,
noncontiguous matrices, and crop or resize edge cases. Test malformed
headers and CRCs, unsupported variants, oversized dimensions, and
missing native dependencies. Measure throughput and peak decoded memory
for the same fixtures. JPEG and additional formats, color management,
interpolation, drawing, and computer vision need separate review.

## References

- [PNG specification](https://www.w3.org/TR/png-3/)
- [Matrix callbacks, #732](https://git.rdenadai.dev/rdenadai/sigil/issues/732) may help subsequent transforms. The core interfaces here have no callback dependency.
