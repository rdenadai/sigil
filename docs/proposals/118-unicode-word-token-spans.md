---
sep: 118
status: proposed
proposed: 2026-12-27
approved:
implemented:
superseded-by:
---

# Unicode Word Token Spans

> **Status:** proposed. Addresses [#747](https://git.rdenadai.dev/rdenadai/sigil/issues/747).

## Motivation

Search, indexing and basic word statistics benefit from a common
Unicode token stream. Applications highlighting matches also need
positions from the original string, including across accents and
multi-byte characters.

## Proposed interfaces

Add `std.formats.tokens`.

- `tokens.words(value: string) -> Iterator[Token]` traverses word tokens
  lazily in source order.
- `Token` has `text: string`, `start: int64`, and `end: int64`.
  Offsets are zero-based Unicode scalar positions, with an inclusive
  start and an exclusive end. For each token,
  `value.slice(token.start, token.end) == token.text`.

```sigil
import std.formats.tokens as tokens

fn main():
    let value = 'Olá, café e cafe\u{301}.'
    for token in tokens.words(value):
        print(value.slice(token.start, token.end))
```

## Semantics

Use Unicode UAX #29 default word boundaries with the same pinned Unicode
version proposed for graphemes in [SEP-107's draft](https://git.rdenadai.dev/rdenadai/sigil/pulls/750).
Compute the boundaries over the original input. Emit each resulting
segment containing a letter (general category `L`) or a number
(general category `N`). Skip standalone punctuation, whitespace, and
symbol-only segments. Keep joining punctuation and combining marks
inside the segment selected by the boundary rules. For example,
`can't` and `3.14` each yield one token, and `Olá` and
`cafe\u{301}` retain the original accent representation. An empty
input yields no tokens.

Default boundaries apply to CJK and other scripts without any
dictionary tailoring. Applications needing language-specific word
segmentation may use a package. Normalization and case folding are
explicit operations on token text. Such transformations may change
length, and stored spans remain positions in the original input.

The iterator retains its source while live and produces owned token
strings. This ensures token text remains usable if the caller drops
the cursor. Traversal keeps the cursor and current segment state
without building a token list or a table of byte offsets. Valid Sigil
strings need no additional decode error. Offset semantics follow
[SEP-071](071-text-operations.md).

## Validation and scope

Run the pinned Unicode `WordBreakTest` fixtures on the boundary engine,
then test the letter/number filter separately. Check original-source
slices for diacritics, apostrophes, decimal numbers, CJK characters,
standalone combining marks, pure emoji, and supplementary-plane
letters. Check prefix traversal and document retention for a large
source. Benchmark output-equivalent token streams in time and peak
memory.

A later extension can use this stream for n-grams or frequency counts
after defining stable ordering. Sentence splitting deserves its own
rules and fixtures. Stemming, tagging, named entities and statistical
models belong in packages.

## References

- [Unicode Text Segmentation](https://www.unicode.org/reports/tr29/)
- [#735, Unicode boundaries](https://git.rdenadai.dev/rdenadai/sigil/issues/735)
