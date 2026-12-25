---
sep: 073
status: accepted
proposed: 2026-12-25
approved: 2026-12-25
implemented:
superseded-by:
---

# Regular Expressions

> **Status:** accepted. Answers #205.

## Motivation

`find`, `split`, and `replace` look for a fixed text. A date in a log, a route such as
`/users/42`, or all addresses in a page need a pattern.

In most languages a pattern can also be a trap: `(a+)+b` takes hours for a line of 40 letters, and
one such request stops a server. Here that cannot happen.

## Proposal

```sigil
import std.regex as regex

fn main() -> None:
    let day = regex.compile(r'(?<year>\d{4})-(\d\d)-(\d\d)')

    print(day.match('due 2026-12-25'))                  # true
    let found = day.find('due 2026-12-25')
    if found is not None:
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
`message` and the `position` of the mistake.

### `Regex`

| Method | Result |
|---|---|
| `match(text)` | `bool`: whether the pattern is somewhere in the text |
| `find(text)` | `Option[Match]`: the first place |
| `find_all(text)` | `list[Match]`: all places, from left to right, not on top of each other |
| `replace(text, with)` | the text with each place replaced; `$1` and `${year}` are groups, `$$` is a `$` |
| `split(text)` | the parts between the places |

For the whole text, write `^` and `$` in the pattern.

### `Match`

| Method | Result |
|---|---|
| `text()` | what was found |
| `start()`, `end()` | where, in characters, as `slice` takes it |
| `get(group)` | `Option[string]`: a group by its number or its name; `None` when it took no part |
| `groups()` | `list[Option[string]]`: all groups from 1 on |

A number or a name that the pattern does not have ends the program, because it is a mistake in the
program.

### What a pattern can have

| | |
|---|---|
| characters | `.`, `[a-z]`, `[^a-z]`, `\d` `\w` `\s` and `\D` `\W` `\S`, `\p{L}` for a class of Unicode |
| how often | `*` `+` `?` `{2}` `{2,}` `{2,5}`, and each with a `?` behind it for as few as possible |
| groups | `(...)`, `(?:...)`, `(?<name>...)`, `a\|b` |
| places | `^` `$` for the text, `\b` `\B` for words |
| switches | at the start: `(?i)` without case, `(?m)` `^` and `$` for each line, `(?s)` `.` also takes a line end |

- `\d`, `\w`, and `\s` know Unicode letters and spaces; `\d` is `0` to `9`, as `char.is_digit`.
- Where two choices fit, the left one wins, as in Python and JavaScript.
- **The time grows with the length of the text, never faster.** So there is no going back to a
  group (`\1`) and no looking around (`(?=...)`). A pattern with one of them gets a message that
  says so.
- A pattern has a limit of 10,000 steps after `{...}` is written out.
- A `Regex` never changes. Compile it once, also in a constant of a module.

### Two additions to the language

1. **`r'...'`**, a text in which `\` is a plain character. Without it, each `\` in a pattern is
written twice. A `'` cannot be in it; `r"..."` is for that. 2. **A reserved word can be the name
of a method**, so that `match` can be one. After a dot, and after `fn` in a class or a protocol,
there is no doubt about its meaning. A framework can then have a method `handle` as well (#507).

## Implementation notes

- An engine of our own in the runtime: Thompson's method with captures (a Pike VM), about 1,000
  lines of C, and a fast search for a fixed beginning. It is the same method as in RE2, Go, and
  Rust.
- Tests: the published RE2 and Go cases for this syntax, a comparison with Python for random
  patterns and texts, the well-known slow patterns with 1 MB of text, wrong patterns, and ASan.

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

## Not included

- `replace` with a function for each place.
- A search in a file that does not fit in memory. Search each line of `file.lines()`.
