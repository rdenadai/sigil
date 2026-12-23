# Strings and Interpolation

**Status: implemented.** See [SEP-005](../../proposals/005-strings.md).

Single-quoted literals create strings. Bytes use a `b` prefix. Character
literals use `c'...'`. Backtick templates interpolate expressions with `{...}`.
Strings are UTF-8 text; `len` and iteration use Unicode scalar values.

## Build a Message from Values

Use a quoted string for fixed text. Use a backtick template when a message
depends on values calculated by the program:

```sigil
fn main() -> None:
    let name: string = 'Ana'
    let greeting: string = `Hello, {name}!`
    let count: int32 = 3
    let banner: string = `count={count}, doubled={count * 2}`
    print(greeting)
    print(banner)
```

The two calls print:

```text
Hello, Ana!
count=3, doubled=6
```

Inside braces, `name` is a value and `count * 2` is an expression. Sigil
evaluates each expression and inserts its text representation. The braces
themselves are not part of the output. A `complex` value appears as `print`
shows it, such as `1+2i`.

Every value that `print` accepts can be interpolated, with the same text:
numbers, collections, records such as `Point { x: 1, y: 2 }`, `Option`, and
`Result`. See [What `print` accepts](08-builtins.md#what-print-accepts). A class
gives its own text with a method `to_string(self) -> string`; without one, its
name appears.

```sigil
class Temperature:
    degrees: int32

    fn new(degrees: int32):
        self.degrees = degrees

    fn to_string() -> string:
        return `{self.degrees} C`

fn main() -> None:
    let today = Temperature(21)
    print(`now: {today}`)
```

This prints `now: 21 C`. `print(today)`, `string(today)`, and
`today.to_string()` give the text of the class alone.

When `to_string` performs an [effect](../04-expert/01-effects.md) or waits for
input, the value must be a variable or a field, as in `{today}`, and not part of
another value.

There is no `+` for strings: `'a' + 'b'` is a compile-time error. Use a template,
or `join` for many parts.

Run [`05-strings-and-interpolation.sl`](../../examples/01-basics/05-strings-and-interpolation.sl)
for the full program, including escape sequences.

## Runtime Behavior

Strings preserve embedded NUL values. `len(string)` counts Unicode scalar
values, iteration yields `char`, and invalid UTF-8 read by `input()` is replaced
with `U+FFFD`.

For example, the full program prints `3` for `len('A\u{0000}B')`: the escaped
NUL is one value in the string, not a terminator. See the SEP for escaping,
Unicode, and byte conversion rules.

## Methods

**Status: implemented.** See [SEP-005](../../proposals/005-strings.md#operations).

| To | Use |
|---|---|
| Search | `contains(text)`, `starts_with(text)`, `ends_with(text)`, `find(text)` |
| Take apart and put together | `split(separator)`, `join(parts)` |
| Make a changed copy | `replace(old, new)`, `trim()` |
| Count | `len()`, the number of Unicode scalar values, as `int64` |

Strings never change, so `replace` and `trim` return a new string. `find` returns
an `Option`: the position in characters, or `None` when the text does not occur.

```sigil
fn main() -> None:
    let line: string = ' ana, bia '
    let names: list[string] = line.trim().split(', ')
    print('-'.join(names))
    print(line.find('bia') ?? -1)
```

This prints `ana-bia` and `6`. `join` is a method of the separator. Calls
to `split` and `replace` with an empty separator or an empty `old` print a
runtime error to stderr and exit with status 1. See
[`05b-string-methods.sl`](../../examples/01-basics/05b-string-methods.sl).

## Order

`<`, `<=`, `>`, and `>=` compare two strings, or two characters, by their Unicode
code points from the first character on. `min`, `max`, and `list.sort` use the same
order.

```sigil
fn main() -> None:
    print('ana' < 'anabela')
    print('10' < '9')
    print('Zoe' < 'ana')
```

This prints `true` three times. It is not the order of a dictionary: capital letters
come before small ones, accented letters after `z`, and `'10'` before `'9'`. A string
and a character do not compare with each other; write `string(c)`. See
[`05c-string-order.sl`](../../examples/01-basics/05c-string-order.sl).

[Previous: Values](03-values.md) | [Basics](README.md) | Next: [Operators](05-operators.md)

Designed in: [SEP-005: Strings and Bytes](../../proposals/005-strings.md).
