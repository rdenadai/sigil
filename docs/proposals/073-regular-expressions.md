---
sep: 073
status: implemented
proposed: 2026-12-25
approved: 2026-12-25
implemented: 2026-12-25
superseded-by:
categories: [text]
depends-on: [005]
related: [071]
---

# Regular Expressions

> **Status:** implemented. Answers #205.

**Guide:** [`std.formats.regex`](../lang/std/formats/regex.md). **Example:** [`30-regular-expressions.sl`](../examples/02-intermediate/30-regular-expressions.sl).

## Motivation

`find`, `split`, and `replace` look for a fixed text. A date in a log, a route such as
`/users/42`, or all addresses in a page need a pattern.

In most languages a pattern can also be a trap: `(a+)+b` takes hours for a line of 40 letters, and
one such request stops a server. Here that cannot happen.

## Proposal

```sigil
import std.formats.regex as regex

fn main() -> None:
    let day = regex.compile(r'(?<year>\d{4})-(\d\d)-(\d\d)')

    print(day.match('due 2026-12-25'))                  # true
    let found = day.find('due 2026-12-25')
    if found is regex.Match:
        print(found.text())                             # 2026-12-25
        print(found.get('year'))                        # 2026
        print(found.get(2))                             # 12

    print(day.replace('due 2026-12-25', '$3/$2/$1'))    # due 25/12/2026
    print(regex.compile(r'\s*,\s*').split('a , b,c'))   # [a, b, c]
```

### Making a pattern

| Function | For |
|---|---|
| `compile(pattern)` | a `Regex`, for a pattern that you write. A mistake in it is an error when the program is compiled |
| `parse(pattern)` | `Result[Regex, RegexError]`, for a pattern that comes from a person or a file |

A pattern that is no literal and is wrong ends the program in `compile`. `RegexError` has a
`message` and the `position` of the mistake, in characters from 0. The compiler reports it as
`E0399` at the literal.

### `Regex`

| Method | Result |
|---|---|
| `match(text)` | `bool`: whether the pattern is somewhere in the text |
| `find(text)` | `Option[Match]`: the first place |
| `find_all(text)` | `list[Match]`: all places, from left to right, not on top of each other |
| `replace(text, replacement)` | the text with each place replaced; `$1` and `${year}` are groups, `$$` is a `$`, and so is a `$` before anything else |
| `split(text)` | the parts between the places |

For the whole text, write `^` and `$` in the pattern.

A place can be empty, as those of `a*` in a text without an `a`. An empty place can follow another
one, but the same one is not found twice: `a*` in `baac` is at 0, from 1 to 3, at 3, and at 4, as in
Python. `replace` and `split` use the places of `find_all`.

### `Match`

| Method | Result |
|---|---|
| `text()` | what was found |
| `start()`, `end()` | where, in characters, as `slice` takes it |
| `get(group)` | `Option[string]`: a group by its number or its name; `None` when it took no part. The number 0 is the whole place |
| `groups()` | `list[Option[string]]`: all groups from 1 on |

A number or a name that the pattern does not have ends the program, because it is a mistake in the
program.

### What a pattern can have

| | |
|---|---|
| characters | `.`, `[a-z]`, `[^a-z]`, `\d` `\w` `\s` and `\D` `\W` `\S`, `\p{L}` for a general category of Unicode, and `\P{L}` for all others |
| escapes | `\n` `\r` `\t` `\0` `\u{e9}`, and a `\` before any sign |
| how often | `*` `+` `?` `{2}` `{2,}` `{2,5}`, and each with a `?` behind it for as few as possible |
| groups | `(...)`, `(?:...)`, `(?<name>...)`, `a\|b` |
| places | `^` `$` for the text, `\b` `\B` for words |
| switches | at the start: `(?i)` without case, `(?m)` `^` and `$` for each line, `(?s)` `.` also takes a line end |

- `\w` and `\s` know Unicode; `\d` is `0` to `9`, as `char.is_digit`. `\w` is a letter, a mark, a
  digit of any script, or `_`, so a word with an accent of its own stays one word.
- `$` is the end of the text, also when the text ends with a new line.
- `(?i)` compares by the simple case folding of Unicode, where a character stays one character: `ß`
  is `ẞ`, but not `SS`.
- Where two choices fit, the left one wins, as in Python and JavaScript.
- **The time grows with the length of the text, never faster.** So there is no going back to a
  group (`\1`) and no looking around (`(?=...)`). A pattern with one of them gets a message that
  says so. The promise is also one for `find_all`, `replace`, and `split`: see the notes below.
- What could be a slip is a mistake: `a**`, `^*`, `{,5}`, an empty `[]`, `[[:alpha:]]`, and a `\`
  before a letter without a meaning. A `{` that does not count, as in `/users/{id}`, is plain.
- A pattern has a limit of 10,000 steps after `{...}` is written out, of 100 groups, and of groups
  that are 100 deep.
- A `Regex` never changes. Compile it once, also in a constant of a module. It is an object, so it
  does not go to a [worker](045-workers-and-isolates.md); send the text of the pattern.

### Two additions to the language

1. **`r'...'`**, a text in which `\` is a plain character. Without it, each `\` in a pattern is
   written twice. A `'` cannot be in it; `r"..."` is for that.
2. **A reserved word can be the name of a method**, so that `match` can be one. After a dot, and
   after `fn` in a class or a protocol, there is no doubt about its meaning. A framework can then
   have a method `handle` as well (#507). This is so for every reserved word in lower case but
   `self` and `super`. A function outside of a class cannot have such a name.

A wrong upper case letter in a reserved word, such as `If`, is an error. `Match` is a name now.

## Implementation notes

- An engine of our own in the runtime: Thompson's method with captures (a Pike VM), about 1,000
  lines of C, and a fast search for a fixed beginning. It is the same method as in RE2, Go, and
  Rust.
- Those engines keep the promise for one search only. `\[.*?\]|\[` in a text of a million `[` finds
  a `[`, but has to read up to the end first, to see that no `]` comes; the next search reads all
  of it again. Here one pass finds all places: the search for the next place starts at once, with a
  lower rank than the one that still looks for a better end, and is dropped if that one succeeds.
- A compiled pattern is a `list[int32]`, so it is freed, shared, and copied as any other list.
- The compiler has a checker of its own in Python for literals, `src/analyzer/regex_patterns.py`. It
  only finds mistakes. A test compares its messages with those of the runtime.
- The general categories and the cases come from `src/runtime/unicode/make_categories.py`. Only
  programs that import `std.formats.regex` have these tables.
- Tests: the published RE2 and Go cases for this syntax, a comparison with Python for random
  patterns and texts, the well-known slow patterns with 1 MB of text, wrong patterns, and ASan.
  Python differs in one point: which groups a repeat has, when its part can be empty.

## Alternatives considered

- **PCRE2.** It is maintained and knows every feature, but some patterns take forever. It has a
  limit for that, so `match` would need a `Result`, and an attacker could reach the limit at will.
- **RE2.** The same promise as here, but in C++, and not on every system.
- **`is_match`.** `match` is shorter, and reads as a question already.
- **Functions with the pattern first**, `regex.match(pattern, text)`. A second way to do
  everything, which hides the cost of the compilation in a loop.

## Decisions

| Question | Decision |
|---|---|
| An engine of our own, or PCRE2? | our own: simple calls without errors, and safe for servers |
| `r'...'` for texts without escapes? | yes, as in Python |
| `match`: anywhere in the text, or the whole text? | anywhere, as in JavaScript and Go |
| An empty place behind another one? | yes, as in Python and JavaScript; Go leaves it out |
| `$` before a new line at the end? | no, as in JavaScript and Go. In Python, `^\d+$` accepts `'12\n'`, which surprises who checks an input |
| A `$` in `replace` without a group behind it? | a plain `$`. A group that does not exist ends the program |

## Not included

- `replace` with a function for each place.
- `\p{...}` for scripts, such as Greek, and the class `[[:alpha:]]`.
- A search in a file that does not fit in memory. Search each line of `file.lines()`.

## Revision history

### Update — 2026-12-28

- Recorded the underlying string dependency and linked general text operations.
