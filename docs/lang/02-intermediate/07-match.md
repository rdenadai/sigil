# Pattern Matching

**Status: implemented.** See [SEP-015](../../proposals/015-match.md).

`match` selects a branch by comparing a value against patterns. Patterns may
bind names and can include guards for additional conditions.

The subject is evaluated once. Arms are checked in source order, and a guard is
evaluated only after its pattern matches and its bindings are available.

```sigil
match value:
    0 => print('zero')
    number if number > 0 => print('positive')
    _ => print('negative')
```

See
[`14-match.sl`](../../examples/02-intermediate/14-match.sl) and the SEP for
binding scope and supported pattern forms. A final unguarded `_` arm is
required; `match` statements discard arm values, while `return match ...`
returns the selected expression value.

[Previous: Decorators](06-decorators.md) | [Intermediate](README.md) | Next: [Advanced](../03-advanced/README.md)
