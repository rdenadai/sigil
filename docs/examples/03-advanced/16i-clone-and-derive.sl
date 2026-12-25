# Copies with `clone`, and methods that the compiler writes with `@derive`

# Each name adds the methods of one protocol, which read the fields in the order of the class.
@derive(Stringable, Equatable, Hashable, Comparable, Cloneable)
class Version:
    pub major: int32
    pub minor: int32

    pub fn new(major: int32, minor: int32):
        self.major = major
        self.minor = minor

@derive(Stringable, Equatable, Cloneable)
class Project:
    pub name: string
    pub version: Version
    pub tags: list[string] = []

    pub fn new(name: string, version: Version):
        self.name = name
        self.version = version

# A subclass has its own `clone` and text, with the fields of both classes.
@derive(Stringable, Cloneable)
class Library(Project):
    pub users: int32 = 0

    pub fn new(name: string, version: Version):
        super(name, version)

# A method that the class writes stays. This copy leaves out the link that leads back.
class Folder:
    pub name: string
    pub parent: Option[Folder] = None

    pub fn new(name: string):
        self.name = name

    pub fn clone(self) -> Folder:
        return Folder(self.name)

# The methods of a generic class exist for the type arguments whose values have the protocol.
@derive(Stringable, Comparable, Cloneable)
class Box[T]:
    pub value: T

    pub fn new(value: T):
        self.value = value

# A record and an enum have everything but an order.
@derive(Comparable)
record Release:
    year: int32
    name: string

@derive(Comparable)
enum Priority:
    Low
    Normal { weight: int32 }
    High

fn changed[T: Cloneable](items: list[T], change: Callable[T, None]) -> list[T]:
    let copy = clone(items)
    for item in copy:
        change(item)
    return copy

fn rename(project: Project) -> None:
    project.name := `{project.name}!`

fn main() -> None:
    let first = Version(1, 2)
    print(first)
    print(first == Version(1, 2))
    print(first < Version(1, 10))
    print({first, Version(1, 2), Version(2, 0)}.len())

    # `clone` copies the objects and collections inside too.
    let project = Project('sigil', first)
    let copy = clone(project)
    copy.version.major := 9
    copy.tags.append('beta')
    print(project)
    print(copy)

    # `[...items]` is a new list with the same objects, and `clone(items)` has objects of its own.
    let projects = [project, Library('core', Version(0, 1))]
    print(changed(projects, rename))
    print(projects)
    print(clone([1, 2]) == [1, 2])

    let root = Folder('root')
    root.parent := root  # sigil-lint: allow(reference-cycle)
    print(clone(root).parent is None)

    print(Box(2) < Box(3))
    print(clone(Box([1, 2])))

    let releases = [Release { year: 2027, name: 'b' }, Release { year: 2026, name: 'c' }]
    releases.sort()
    print(releases)
    let priorities = [Priority.High, Priority.Normal { weight: 2 }, Priority.Low, Priority.Normal { weight: 1 }]
    priorities.sort()
    print(priorities)
