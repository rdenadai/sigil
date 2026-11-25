# Pattern Matching

**Status: implemented.** See [SEP-015](../../proposals/015-match.md).

Tuple patterns can end in `...tail` or `..._`. Fixed-tuple tails retain their
fixed tuple type. For `tuple[T, ...]`, `(head, ...tail)` binds the tail as
`Option[tuple[T, ...]]`, with `None` for an empty tail. Other variadic tuple
patterns are not supported. See [SEP-033](../../proposals/033-surface-ergonomics.md)
and [`18-destructuring.sl`](../../examples/02-intermediate/18-destructuring.sl).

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

List patterns can match an exact length or bind a final rest:

```sigil
match values:
    [] => print(0)
    [head, ...tail] => print(head)
    _ => print(0)
```

`[a, b]` matches exactly two elements. `[head, ...tail]` matches one or more;
`tail` is a new list, including when empty. Its elements retain any existing
frozen state. The extension is implemented under
[SEP-033](../../proposals/033-surface-ergonomics.md); see
[`18-destructuring.sl`](../../examples/02-intermediate/18-destructuring.sl).

See
[`14-match.sl`](../../examples/02-intermediate/14-match.sl) and the SEP for
binding scope and supported pattern forms. A final unguarded `_` arm is
required unless the final arm is an irrefutable tuple rest pattern or an
unguarded rest-only list pattern. `match`
statements discard arm values, while `return match ...` returns the selected
expression value.

[Previous: Decorators](06-decorators.md) | [Intermediate](README.md) | Next: [Advanced](../03-advanced/README.md)
