# Comments and layout

# Indentation-based blocks use four spaces per level.
fn main() -> None:
    # Line comments start with `#` and run to end of line.
    let greeting: string = 'hello'
    if greeting == 'hello':
        print(greeting)

    # Inside brackets a line can break anywhere, at any indentation.
    let sizes = [
        1, 2,
        3,
    ]
    let total = (
        sizes.get(0)
        + sizes.get(1)
        + sizes.get(2)
    )
    print(total)

# A blank line separates top-level declarations.
fn other() -> None:
    return
