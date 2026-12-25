# A value that can be absent: test it once, and then use it as the value that it is

class Folder:
    pub name: string
    pub parent: Option[Folder]

    fn new(name: string, parent: Option[Folder] = None):
        self.name = name
        self.parent = parent

fn find(names: list[string], wanted: string) -> Option[int64]:
    for index in 0..names.len():
        if names.get(index) == wanted:
            return index
    return None

# After the `if` leaves the function, `folder` is a `Folder`.
fn title(folder: Option[Folder]) -> string:
    if folder is None:
        return 'nothing'
    return `the folder {folder.name}`

# The loop runs while there is a folder, and the assignment makes it optional again.
fn path(start: Folder) -> string:
    let names: list[string] = []
    let place: Option[Folder] = start
    loop place is not None:
        names.append(place.name)
        place := place.parent
    return ' < '.join(names)

# An assignment makes the name optional again, but only for the code that runs after it.
fn near_root(start: Folder) -> string:
    let place = start.parent
    if place is None:
        return 'a root'
    if place.parent is not None:
        place := place.parent
    else:
        return `right under {place.name}`
    return `somewhere under {place?.name ?? 'nothing'}`

fn between(low: Option[int32], high: Option[int32], number: int32) -> bool:
    return (low is None or number >= low) and (high is None or number <= high)

# The guard of an arm is a test too.
fn seat(row: int32, name: Option[string]) -> string:
    return match row:
        1 if name is not None => `the front row, for {name.upper()}`
        1 => 'the front row'
        _ => `row {row}`

fn main() -> None:
    let home = Folder('home')
    let work = Folder('work', home)
    print(title(work))
    print(title(home.parent))
    print(path(work))
    print(near_root(work))
    print(near_root(Folder('today', work)))

    print(between(1, None, 5))
    print(between(1, 4, 5))

    print(seat(1, 'ana'))
    print(seat(1, None))

    let place = find(['ana', 'bia'], 'bia')
    print(place is not None ? place + 1 : 0)

    # `??` gives another value for None, and `?.` uses a member only when there is a value.
    print(find(['ana'], 'rui') ?? -1)
    print(home.parent?.name ?? 'no parent')

    # A `match` has an arm for each of them.
    print(match place:
        None => 'missing'
        found: int64 => `at {found}`
    )
