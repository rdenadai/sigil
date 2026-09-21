# Control Flow

**Status: partial.** See [SEP-006](../../proposals/006-control-flow.md).

`if` selects a block. `loop` repeats a block. `break` exits the nearest loop
and `continue` starts its next iteration. A conditional expression provides a
compact value-producing alternative.

```sigil
fn main() -> None:
    let counter: int32 = 0
    loop counter < 3:
        if counter == 2:
            break
        counter += 1
```

The exact mutable-binding spelling and loop forms are defined by the grammar
and proposal. See [`06-control-flow.sl`](../../examples/01-basics/06-control-flow.sl)
for compiler-supported forms.

`loop condition` checks the condition before each iteration. `break` exits the
nearest loop; `continue` skips to the next condition check. `for` consumes
ranges, arrays, lists, sets, and current byte-oriented strings whose loop value
is `int8`. Direct map and
tuple iteration is not available in the complete pipeline, and indexed binding
does not apply to ranges.

[Previous: Operators](05-operators.md) | [Basics](README.md) | Next: [Functions](07-functions.md)
