# Pattern Matching

**Status: implemented.** See [SEP-015](../../proposals/015-match.md).

Use `match` to choose an action or a result based on a value, its shape, or
both. A pattern can introduce a name that is available in the guard and arm.

## Classify a Value

```sigil
fn classify(value: int32) -> string:
    return match value:
        0 => 'zero'
        1 or 2 => 'one or two'
        3..=10 as n if n % 2 == 0 => 'even in [3, 10]'
        3..=10 as n => 'odd in [3, 10]'
        _ => 'other'
```

| Input | Result | Which arm wins |
|---|---|---|
| `2` | `one or two` | The `or` pattern matches either literal. |
| `4` | `even in [3, 10]` | The range matches, binds `n`, and the guard passes. |
| `5` | `odd in [3, 10]` | The guard fails, so matching continues to the unguarded range. |
| `11` | `other` | No earlier pattern matches, so `_` catches it. |

Sigil evaluates the input once and uses the first arm whose pattern and guard
both succeed. Put specific arms first; moving the unguarded range above the
guarded one would also classify `4` as odd. `return match` returns the selected
value. A `match` statement, by contrast, uses the selected arm for its action
and discards the value.

The first four lines of output from
[`14-match.sl`](../../examples/02-intermediate/14-match.sl) are the results
above. The same program also matches a tuple: `(1, b)` requires its first item
to be `1` and binds its second item to `b`.

## Match a Collection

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

Fixed tuple patterns can also end in `...tail` or `..._`. A fixed tuple tail
retains its fixed tuple type. For `tuple[T, ...]`, `(head, ...tail)` binds the
tail as `Option[tuple[T, ...]]`, with `None` for an empty tail, and
`(...rest,)` binds the whole tuple. Other variadic tuple patterns are not
supported. A `match` subject can be a `perform`; each resumed branch matches its
own value.

A final unguarded `_` arm is required unless the final arm is an irrefutable
tuple pattern or an unguarded rest-only list pattern. See
[the monitor's error handling](../temperature-monitor.md#3-validate-each-sensor-reading)
for a `match` on `Ok` and `Err`.

## Match a Union Member

**Status: proposed.** Taking a member back out of a `Union[...]` is not
available yet. [SEP-043](../../proposals/043-union-type-patterns.md) proposes
type patterns such as `n: int32 => ...` and `Point { x, y } => ...`, a
`value is T` test that narrows a local name, and a check that every member is
handled.

[Previous: Decorators](06-decorators.md) | [Intermediate](README.md) | Next: [Advanced](../03-advanced/README.md)
