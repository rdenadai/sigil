# Strings and Bytes

> **Status:** parser, analyzer, and native code generation implemented.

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

## See also

- [Variables](02-variables.md) for bindings that store interpolated strings.
- [Functions](07-functions.md) for `print` invocations and parameter passing.
