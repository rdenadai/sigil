# Empty literals that take their type from what is around them

# One arm gives the element type, so the empty list needs no declaration.
fn tags(text: string) -> int64:
    let found = text == '' ? [] : text.split(',')
    return found.len()

# An arm that is None makes the result an Option of the other arms.
fn report(code: int32) -> string:
    let problem = match code:
        0 => None
        404 => 'not found'
        _ => 'failed'
    return problem ?? 'fine'

fn main() -> None:
    print(tags(''))
    print(tags('red,green'))
    print(report(0))
    print(report(404))

    # The elements of a list share one type, and {} becomes a map here.
    let rows = [[], [1, 2], []]
    let scores = [{}, {'ana': 9}]
    print(rows)
    print(scores)

    # Nothing decides the type here, so the declaration does.
    let names: list[string] = []
    print(names == [])
