# Hygienic Macros

**Status: proposed.** See [SEP-027](../../proposals/027-macros.md).

A macro is a template for code. The compiler replaces each use with the
template, filled in with the code the caller wrote, before it checks types.

```sigil
# Proposed form:
macro fn unless(condition, body):
    if not $condition:
        $body

unless n > 0:
    print('not positive')
```

Names in the template and names in the caller's code never mix. That is what
"hygienic" means.

Macros are not implemented. Use a function, a [decorator](../02-intermediate/06-decorators.md),
or generics. See [`25-macros.sl`](../../examples/04-expert/25-macros.sl) for the
reserved syntax.

[Previous: Hot reload](05-hot-reload.md) | [Expert](README.md) | Next: [Iterators](07-iterators.md)

Designed in: [SEP-027: Hygienic Macros](../../proposals/027-macros.md).
