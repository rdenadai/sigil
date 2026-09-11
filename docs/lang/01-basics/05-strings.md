# Strings and Bytes

> **Status:** parser-only

Strings use single quotes. Backtick templates interpolate expressions. Byte
literals use the `b` prefix. Double-quoted strings are not part of the Sigil
syntax.

```sigil
let name = 'Ana'
let greeting: string = `{name}, welcome`
let newline: byte = b'\x0a'
```

## Forms

| Form | Meaning | Example |
|---|---|---|
| `'...'` | String literal | `'hello'` |
| `` `...` `` | Interpolated string template | `` `Hello {name}` `` |
| `b'...'` | Byte literal | `b'\x0a'` |

Interpolation is available only inside backticks. Braces inside single-quoted
strings are ordinary characters.

The lexer preserves byte escape text. Decoding and runtime string behavior
belong to later compiler stages.
