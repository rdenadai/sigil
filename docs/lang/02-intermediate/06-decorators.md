# Decorators

**Status: partial; parser-supported, semantic analysis incomplete.** See
[SEP-014](../../proposals/014-decorators.md).

Decorators are declarations placed above a function, class, or other supported
declaration. They describe a transformation or registration applied to the
declaration.

```sigil
@trace
fn greet() -> None:
    print('hello')
```

Decorator semantic analysis is not complete and the compiler does not currently
support this feature end to end. The syntax is preserved in
[`13-decorators.sl`](../../examples/02-intermediate/13-decorators.sl), which is
currently a strict semantic xfail. The proposal defines ordering and argument
rules.

[Previous: Modules](05-modules.md) | [Intermediate](README.md) | Next: [Match](07-match.md)
