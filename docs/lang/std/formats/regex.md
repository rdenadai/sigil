# `std.formats.regex`: Regular Expressions

**Status: implemented.**

A pattern describes a form of text, such as a date or an address. Use one when `find`, `split`, and
`replace` of a [string](../../01-basics/04-strings.md#methods), which look for a fixed text, are not enough:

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

In `r'...'` a `\` is a plain character. Complete program:
[`30-regular-expressions.sl`](../../../examples/02-intermediate/30-regular-expressions.sl).

## Make a pattern

```text
fn compile(pattern: string) -> Regex
fn parse(pattern: string) -> Result[Regex, RegexError]
```

- Use `compile` for a pattern that you write. A mistake in it is an [error of the
  compiler](../../tools/errors.md), with the position. When the pattern is not a literal, the mistake ends the program.
- Use `parse` for a pattern that comes from a person or a file. A `RegexError` has a `message` and
  a `position`, in characters from 0.
- Compile a pattern once, for example in a constant of the module: `const DAY = regex.compile(...)`.
- A `Regex` cannot go to a [worker](../concurrent/worker.md). Send the text of the pattern, and compile it there.

## Search

```text
class Regex:
    fn match(text: string) -> bool
    fn find(text: string) -> Option[Match]
    fn find_all(text: string) -> list[Match]
    fn replace(text: string, replacement: string) -> string
    fn split(text: string) -> list[string]

class Match:
    fn text() -> string
    fn start() -> int64
    fn end() -> int64
    fn get(group: Union[int64, string]) -> Option[string]
    fn groups() -> list[Option[string]]
```

- `match` looks anywhere in the text. For the whole text, write `^` and `$` in the pattern.
- A `Match` is one place in the text. `start` and `end` count characters, as `slice` does.
- A group is a part of the pattern in `(...)`. `get` takes its number, from 1 on, or its name. It
  gives `None` when the group took no part, as `(b)` in `a|(b)`. A group that the pattern does not
  have ends the program.
- In a replacement, `$1` and `${year}` are groups, and `$$` is a `$`. Write `${1}0` for a group with
  a digit behind it.
- All of them are [pure](../../04-expert/12-pure-functions.md).

## What a pattern can have

| Write | For |
|---|---|
| `.` | any character but a new line |
| `[a-z_]`, `[^a-z]` | one of these characters, or any other |
| `\d`, `\w`, `\s` | a digit from `0` to `9`; a letter, digit, or `_` of any language; a space |
| `\D`, `\W`, `\S` | any other character |
| `\p{L}`, `\P{L}` | a [general category](https://www.unicode.org/reports/tr44/#General_Category_Values) of Unicode, such as `L`, `Lu`, or `Sc`, or any other character |
| `\n`, `\t`, `\r`, `\0`, `\u{e9}` | a character by its code |
| `\.`, `\\` | a sign that has a meaning in a pattern |
| `a*`, `a+`, `a?` | any number of times, at least once, at most once |
| `a{2}`, `a{2,}`, `a{2,5}` | that many times |
| `a*?`, `a{2,5}?` | the same, but as few as possible |
| `ab\|cd` | one or the other. Where both fit, the left one wins |
| `(...)`, `(?<name>...)`, `(?:...)` | a group, a group with a name, and only brackets |
| `^`, `$` | the start and the end of the text |
| `\b`, `\B` | the edge of a word, and a place that is none |
| `(?i)`, `(?m)`, `(?s)` | at the start of the pattern: without case, `^` and `$` for each line, and `.` also for a new line |

## Time

A pattern of a stranger, or a long text, cannot stop a program. The time grows with the length of
the text and with that of the pattern, and never faster, also for `(a+)+b`, which can take hours in
other languages. For this reason, a pattern cannot refer to a group (`\1`) or look around (`(?=...)`).

A pattern has at most 10,000 steps, about one for each character with every `{...}` written out, and at
most 100 groups.

[Standard library](../README.md)

Designed in: [SEP-073: Regular Expressions](../../../proposals/073-regular-expressions.md).
