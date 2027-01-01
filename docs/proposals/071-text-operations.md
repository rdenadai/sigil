---
sep: 071
status: implemented
proposed: 2026-12-25
approved: 2026-12-25
implemented: 2026-12-25
superseded-by:
categories: [text]
depends-on: [005]
related: [073]
---

# Text Operations

> **Status:** implemented. Answers #211. Extends the methods of [SEP-005](005-strings.md).

**Guide:** [Strings](../lang/01-basics/04-strings.md#case-parts-and-columns). **Example:** [`05d-text-operations.sl`](../examples/01-basics/05d-text-operations.sl).

## Motivation

A `string` can search, split, and trim, but it cannot become lower case, give a part of itself, or
line up in a column. `find` gives a position that no method accepts. HTTP needs `lower` for the
names of headers (#207).

## Proposal

More methods for `string`. Nothing to import:

```sigil
fn main() -> None:
    let title = 'Olá, Mundo'
    print(title.lower())                          # olá, mundo
    print(title.slice(0, 3))                      # Olá
    print(title.slice(-5))                        # Mundo

    let (name, value) = 'Host: example.com'.split_once(':') ?? ('', '')
    print(value.trim())                           # example.com

    print(`{'tea'.pad_end(8, '.')}{(3.5).to_string(decimals=2).pad_start(6)}`)      # tea.....  3.50
    print(`{'coffee'.pad_end(8, '.')}{(12.25).to_string(decimals=2).pad_start(6)}`) # coffee.. 12.25
```

| Method | Result |
|---|---|
| `lower()`, `upper()` | the text in lower or upper case |
| `slice(start, end=len)` | the characters from `start` to before `end` |
| `split_once(separator)` | `Option[tuple[string, string]]`: what is before and after the first one |
| `lines()` | `list[string]`: the lines, without their ends |
| `trim_start()`, `trim_end()` | like `trim`, at one side |
| `pad_start(width, fill=' ')`, `pad_end(width, fill=' ')` | at least `width` characters long |
| `repeat(count)` | the text so many times |
| `find_last(text)` | like `find`, from the end |

`char` gets `is_letter()`, `is_digit()`, `is_space()`, `lower()`, and `upper()`; the last two give
a `string`, because `'ß'` in upper case is `SS`.

Every float gets `to_string(decimals=2)`: exactly so many digits after the point, up to 100. The
result is the decimal closest to the value of the float, and the even one when two are as close.
Without `decimals`, `to_string` stays as it is.

### Rules

- Positions count characters (`char`), as `len` and `find` do.
- `slice` never fails. A position below zero counts from the end, one past the end is the end, and
  a start behind the end gives an empty text.
- Case follows the full mapping of Unicode, never the language of the computer. The text can get
  longer. A `Σ` at the end of a word becomes `ς`. Compare without case as `a.lower() == b.lower()`.
- `is_letter` is the property `Alphabetic`, `is_digit` is `0` to `9` only, so that `int32(text)`
  can read what it accepts, and `is_space` is what `trim` removes.
- `lines` ends a line at `\n` and at `\r\n`. A text that ends with `\n` has no empty last line.
- A negative count or width, and an empty separator, end the program, as in `split`. So does a
  number of decimals that is not from 0 to 100. `fill` is one `char`, and takes a text literal of
  one character: `'.'` is read as `c'.'` there.
- `find_last('')` is the length of the text, as `find('')` is `0`.
- `to_string(decimals=2)` keeps the sign of what it rounds: `-0.001` gives `-0.00`. An infinity and
  a NaN have their text without digits, `inf` and `nan`.
- All of them are pure, and work in `comptime`.

## Implementation notes

- C helpers beside those of `trim`, with a fast way for ASCII. The tables are in
  `src/runtime/unicode`, for any C file of the runtime (`unicode.h`). Its script `make_tables.py`
  makes them: case from Python's `unicodedata`, and `Alphabetic`, which Python does not have, from
  the Unicode Character Database. They name their version, now 15.1.0.
- Tests: all characters against Python, the longer results, the Greek final sigma, and texts of 10
  MB.

## Alternatives considered

- **A module `std.text`.** The methods of today are on the text. Two places are one too many.
- **`text.format('{}', name)`.** Templates do this, and the compiler checks them.
- **A format in the template**, `{price:.2}`. A small language of its own, to learn and to read.
- **`text[0:3]`.** New syntax for one method, and `text[i]` is an error today on purpose
  ([SEP-005](005-strings.md)).

## Not included

- `normalize` (`é` as one character or as two) and characters as people count them. Both need
  large tables, and few programs need them.
- The rules of one language, such as the Turkish `i`.
- Groups of thousands. They depend on the country.

## Revision history

### Update — 2026-12-28

- Linked text operations to the underlying string contract and regular expressions.
