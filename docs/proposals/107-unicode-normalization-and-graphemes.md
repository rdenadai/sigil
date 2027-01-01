---
sep: 107
status: accepted
proposed: 2026-12-27
approved: 2026-12-29
implemented:
superseded-by:
categories: [text]
depends-on: [028, 071]
related: [005, 062]
---

# Unicode Normalization and Graphemes

> **Status:** accepted on 2026-12-29. Implementation tracked in [#735](https://git.rdenadai.dev/rdenadai/sigil/issues/735).

## Motivation

[SEP-071](071-text-operations.md) gives strings scalar indexing, slicing, case
conversion and line operations. Comparing canonically equivalent text, matching
text without case, and selecting what readers perceive as one character need
different operations.

## Interfaces

Add `std.formats.text`.

| Candidate function | Behavior |
| --- | --- |
| `text.normalize(value: string, form: Normalization = Normalization.NFC) -> string` | Normalize using NFC, NFD, NFKC or NFKD. |
| `text.casefold(value: string) -> string` | Apply full default Unicode case folding. |
| `text.graphemes(value: string) -> Iterator[Grapheme]` | Traverse extended grapheme clusters. A `Grapheme` has `text: string`, `start: int64`, and `end: int64`. |

```sigil
import std.formats.text as text

fn main():
    print(text.casefold('Straße'))
    print(text.normalize('e\u{301}') == 'é')
```

## Semantics

Use Unicode 17.0.0 for normalization, case folding and
segmentation. Publish the version, table generation procedure and Unicode
data license with the implementation. Locale-independent folding may expand
scalars. Normalization and folding are separate calls. Neither changes
string equality or the spelling a caller stored.

Grapheme ranges are half-open scalar offsets over the original text, compatible
with `string.slice(start, end)`. The cursor reads one cluster at a time and
retains its source while it is live. Yield owned cluster strings so consumers
can keep results after dropping the cursor. Traversal is locale independent
and does not modify byte, scalar or grapheme count semantics elsewhere.

Terminal display width is a separate contract. Defer it until tabs, control
sequences, ambiguous-width characters and emoji have a documented policy.
Word and sentence segmentation share these tables with [SEP-118](https://git.rdenadai.dev/rdenadai/sigil/pulls/752).

## Complete example

```sigil
import std.formats.text as text

fn key(value: string) -> string:
    let decomposed = text.normalize(value, text.Normalization.NFD)
    return text.normalize(text.casefold(decomposed))

fn main() -> Result[None, PipelineError]:
    let name = 'Cafe\u{301}'
    print(key(name) == key('CAFÉ'))  # true
    print(key('Straße'))             # strasse
    for part in text.graphemes(name):
        print(part.start)
        print(part.end)
        print(name.slice(part.start, part.end))
    return Ok(None)
```

The loop propagates `PipelineError` under
[SEP-028](028-iterator-values-and-consumption.md#for-consumption).
Even for immutable input the public cursor type is `Iterator[Grapheme]`.
It distinguishes exhaustion from failure and preserves errors through
aliases and pipeline adapters. A loop over that type must propagate
failure to the caller, including when the particular source cannot fail
during decoding.

The four original spans are [0, 1), [1, 2), [2, 3) and [3, 5).
The last contains two scalars. A normalized copy has its own offsets.
The example defines an application comparison key. It makes no promises
about identifier safety, locale-specific sorting or visual similarity.

## Implementation notes

Implement all three operations in Sigil. Generate read-only lookup tables
with a Sigil tool from the [Unicode 17.0.0 character database](https://www.unicode.org/Public/17.0.0/ucd/).
Check in the generated data, input checksums, license notice and regeneration
command. Ordinary builds and programs run offline without a Unicode library.
Regenerate twice and compare output byte for byte. Reject a missing,
modified or mixed-version input before replacing any table.

- For [normalization](https://www.unicode.org/reports/tr15/tr15-57.html),
  read UnicodeData and DerivedNormalizationProps. Recursively decompose,
  taking compatibility mappings only for NFKC and NFKD. Stably order by
  combining class within each sequence. Compose for NFC and NFKC, respecting
  blocking and full composition exclusions. Implement Hangul algorithmically.
- For case folding, use the common and full mappings from CaseFolding.
  Preserve a scalar without a mapping. Exclude the Turkic overrides and
  simple alternatives. An empty string stays empty.
- For [default extended grapheme boundaries](https://www.unicode.org/reports/tr29/tr29-47.html),
  use GraphemeBreakProperty, Extended_Pictographic from emoji data and
  Indic_Conjunct_Break from DerivedCoreProperties. Keep an incremental
  cursor with regional-indicator parity and the context for emoji and
  Indic sequences. Share the property lookup and scalar cursor with
  SEP-118. Keep distinct state machines for each boundary algorithm.

Group contiguous ranges and deduplicate expansion sequences. Separate
property families so linking only case folding can omit normalization
mappings. A future Unicode upgrade must update every consumer together,
publish changed boundary examples and rerun the conformance suites.

## Errors, performance and memory

Valid strings and the closed normalization enum require no recoverable
decode error. Invalid bytes remain the decoder's responsibility. Check
expanded lengths before allocation under existing string limits. Never
truncate long combining sequences or silently insert a boundary.

Target linear traversal in input plus output size for fixed Unicode tables.
Use stable buckets by combining class for unusually long sequences to avoid
quadratic reordering. Normalization needs scratch proportional to the
longest pending sequence. A cursor retains the input and the current
cluster, with no index for the whole string. Avoid repeatedly slicing from
the start by tracking byte positions alongside scalar offsets.

## Decisions and alternatives considered

Use generated tables and Sigil code to pin behavior across operating
systems. ICU or utf8proc would add a platform dependency. Lowercasing alone
misses expanding folds. Making normalization implicit in equality would
change map keys and stored text. Keep all transformations explicit.

## Validation

Run NormalizationTest, CaseFolding mappings and GraphemeBreakTest for the
pinned version. Verify normalization idempotence, cluster reconstruction
and offset round trips. Cover empty input, decomposed accents, emoji with
joiners, flags, Hangul, Indic conjuncts and long combining runs. Drop the
cursor before inspecting a retained cluster. Check the example with a
typed iterator stub before the scanner exists. Removing the result type
and the final return must produce E0369. Benchmark ASCII, multilingual
text and adversarial long clusters in `tests/benchmarks/`, including early
exit after one cluster. Report bytes per second, peak memory, cold startup
and linked size for each operation alone and for all three together.

## Revision history

### Update — 2026-12-28

- Selected generated Unicode 17.0.0 tables shared with tokenization, with no runtime
  provider.
- Corrected the grapheme loop to propagate `PipelineError` as required by SEP-028.
- Indexed the proposal under `text` and recorded prerequisites for implementation
  planning.

### Update — 2026-12-29

- Accepted the Unicode APIs. Existing string operations are unchanged.
