---
sep: 107
status: proposed
proposed: 2026-12-27
approved:
implemented:
superseded-by:
---

# Unicode Normalization and Graphemes

> **Status:** proposed. Answers [#735](https://git.rdenadai.dev/rdenadai/sigil/issues/735).

## Motivation

[SEP-071](071-text-operations.md) gives strings scalar indexing, slicing, case
conversion and line operations. Comparing canonically equivalent text, matching
text without case, and selecting what readers perceive as one character need
different operations.

## Proposed interfaces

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

Use one pinned Unicode data version for normalization, case folding and
segmentation. Publish the version, table generation procedure and Unicode
data license with the implementation. Locale-independent folding may expand
scalars. Normalization and folding are separate calls; neither changes
string equality or the spelling a caller stored.

Grapheme ranges are half-open scalar offsets over the original text, compatible
with `string.slice(start, end)`. The cursor reads one cluster at a time and
retains its source while it is live. Yield owned cluster strings so consumers
can keep results after dropping the cursor. Traversal is locale independent
and does not modify byte, scalar or grapheme count semantics elsewhere.

Terminal display width is a separate contract. Defer it until tabs, control
sequences, ambiguous-width characters and emoji have a documented policy.
Tokenization of words and sentences is separate work in #747.

## Validation

Use the normalization, case folding and grapheme boundary fixtures for the
selected Unicode version. Add decomposed accents, full case expansion, emoji
joined by a zero-width joiner, flags, Hangul and text outside the basic plane.
Verify every span round-trips with existing slicing and preserves the source
on reconstruction. Measure table growth, startup cost and traversal memory.
