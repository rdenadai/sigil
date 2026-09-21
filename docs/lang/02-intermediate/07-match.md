# Pattern Matching

**Status: partial.** See [SEP-015](../../proposals/015-match.md).

`match` selects a branch by comparing a value against patterns. Patterns may
bind names and can include guards for additional conditions.

The following is illustrative syntax; semantic analysis is not complete and
the linked corpus program is a strict semantic xfail.

```sigil
match value:
    0 => print('zero')
    number if number > 0 => print('positive')
    _ => print('negative')
```

See
[`14-match.sl`](../../examples/02-intermediate/14-match.sl) and the SEP for
exhaustiveness, binding scope, and future pattern forms.

[Previous: Decorators](06-decorators.md) | [Intermediate](README.md) | Next: [Advanced](../03-advanced/README.md)
