---
sep: 118
status: accepted
proposed: 2026-12-27
approved: 2026-12-29
implemented:
superseded-by:
categories: [text, collections]
depends-on: [028, 071, 107]
related: [005, 062]
---

# Unicode Word and Sentence Spans

> **Status:** accepted. Addresses [#747](https://git.rdenadai.dev/rdenadai/sigil/issues/747).

## Motivation

A search result needs offsets into the user's original text. A reading
application needs complete sentences, including the punctuation that ends
them. Splitting at spaces loses information about both. Use one cursor
contract for these tasks and share the language's Unicode tables.

## Proposed interfaces

Add `std.formats.tokens`.

- `tokens.words(value: string) -> Iterator[Token]` yields word segments
  containing at least one letter or number, in source order.
- `tokens.sentences(value: string) -> Iterator[Token]` yields every nonempty
  sentence segment in source order, including punctuation and spacing.
- `Token` is a record with `text: string`, `start: int64` and `end: int64`.
  These zero-based Unicode scalar positions include the start and exclude
  the end. Each token satisfies `value.slice(token.start, token.end) == token.text`.

For physical lines use the existing `value.lines()` of
[SEP-071](071-text-operations.md). It removes line endings. Sentence spans
retain every scalar, including CR and LF.

## Complete examples

```sigil
import std.formats.tokens as tokens

fn main() -> Result[None, PipelineError]:
    let value = 'Olá, café e cafe\u{301}.'
    for token in tokens.words(value):
        print(value.slice(token.start, token.end))
    return Ok(None)
```

| Text | Start | End |
|---|---|---|
| `Olá` | 0 | 3 |
| `café` | 5 | 9 |
| `e` | 10 | 11 |
| `cafe\u{301}` | 12 | 17 |

The last accent occupies its own scalar position. Normalizing the source
before tokenization would invalidate the stored offsets.

```sigil
import std.formats.tokens as tokens

fn main() -> Result[None, PipelineError]:
    let value = 'Ready? Go!'
    for sentence in tokens.sentences(value):
        print(sentence.start)
        for word in tokens.words(sentence.text):
            print(sentence.start + word.start)
    return Ok(None)
```

The spans are `[0, 7)` for `Ready? ` and `[7, 10)` for `Go!`. Word
positions inside a sentence are relative to its own string. The example
prints 0, 0, 7, 7 on separate lines.

## Semantics

Apply default word and sentence boundaries from Unicode 17.0.0 UAX #29,
using the version shared with [SEP-107](107-unicode-normalization-and-graphemes.md).
Compute boundaries before filtering. A word segment qualifies if any scalar
has general category L or N, including decimal and other numbers. Keep
joining punctuation and combining marks inside the original segment.
For example `can't` and `3.14` each yield one word. Standalone punctuation,
symbol-only segments and isolated combining marks yield no words.

Sentence segmentation has no category filter. Adjacent spans meet exactly.
Concatenating the returned text reconstructs the source even when it is
only whitespace. Trailing whitespace belongs to the segment chosen by the
boundary rules. Never trim individual spans. Empty input yields no tokens
from either iterator.

Apply the defaults across scripts, including CJK. These rules offer no
dictionary tailoring, locale-specific abbreviation handling or inference of
author intent. Case folding and normalization apply explicitly to the output
text. Neither changes the meaning of offsets into the original source.

## Error handling and ownership

Both examples propagate `PipelineError` because a `for` loop over any
`Iterator[T]` must distinguish failure from normal exhaustion under
[SEP-028](028-iterator-values-and-consumption.md). Immutable text needs
no exception to the shared cursor contract.

Valid strings require no decoding error or fallible constructor. Decode
external bytes before calling these functions. Iterators obey ordinary
cursor aliasing, exhaustion and downstream error behavior. Each cursor
retains the source while needed. Returned strings own their text and remain
valid after the cursor is dropped. Releasing the last cursor must release
the source when no other references exist.

## Implementation notes

Implement both scanners in Sigil with generated word, sentence and general
category tables shared with SEP-107. Record source files, checksums,
generator version and Unicode license. No external segmentation dependency
or runtime download is required. Advance byte and scalar positions together.
Store candidate boundaries and enough context to handle ignored characters,
lookahead and regional indicator parity. Copy the selected byte range once
when yielding. A repeated scalar slice from the beginning of the source
would risk quadratic cost.

## Performance and memory

Target O(n) traversal for n input scalars plus the cost of copied output.
Keep bounded scanner state, the retained input and current result. A single
sentence can span the entire source. Lazy traversal cannot guarantee a
constant first-token latency. Benchmark first-token latency, full traversal,
peak RSS and generated table size in `tests/benchmarks/` with ASCII,
combining runs, mixed scripts and long punctuation-free passages.
Compare normal and optimized builds on equivalent output. Double the input
size to detect repeated scans and measure early cursor disposal separately.

## Alternatives considered

Whitespace splitting breaks contractions and punctuation handling. A borrowed
substring could keep an entire book alive after the caller saves one token.
Owned text gives predictable retention. Byte offsets would need conversion
before calling the existing scalar-based slice API.

## Decisions

Use default Unicode boundaries for both operations and share one pinned
data release. When changing that release, publish changed boundaries for
a representative corpus so users can rebuild stored indexes deliberately.

## Validation

Run `WordBreakTest.txt` and `SentenceBreakTest.txt` on the underlying
boundary engine before filtering. Test the word filter independently.
Check the slice identity, monotonic nonoverlap, sentence reconstruction and
exact exhaustion. Cover Arabic numerals, apostrophes, decimal points,
Hangul, CJK, supplementary-plane letters, emoji sequences, CRLF, isolated
marks and empty input. Compare each saved token after dropping the cursor.

## Not included

BPE, WordPiece, language-specific dictionaries, stemming and classification
belong in external packages.

## References

- [Unicode Text Segmentation, revision 47](https://www.unicode.org/reports/tr29/tr29-47.html)
- [Unicode 17.0.0 boundary properties and tests](https://www.unicode.org/Public/17.0.0/ucd/auxiliary/)

## Revision history

### Update — 2026-12-28

- Added sentence segmentation alongside words and retained offsets in the original
  Unicode text.
- Updated both iterator loops to propagate `PipelineError` under SEP-028.
- Indexed the proposal under `text`, `collections` and recorded prerequisites for
  implementation planning.

### Update — 2026-12-29

- Recorded design approval in [PR #752](https://git.rdenadai.dev/rdenadai/sigil/pulls/752).
  Implementation and validation are pending.
- Added SEP-107 as a dependency now that its shared Unicode contract is available.
