# Order: `compare`, and the protocol Comparable

class Version:
    pub major: int32
    pub minor: int32

    pub fn new(major: int32, minor: int32):
        self.major = major
        self.minor = minor

    # Negative when self comes first, zero for the same place, positive when other comes first.
    # `<`, `<=`, `>`, `>=`, `min`, `max` and `sort` all use it.
    pub fn compare(self, other: Self) -> int32:
        if self.major != other.major:
            return self.major.compare(other.major)
        return self.minor.compare(other.minor)

    pub fn to_string(self) -> string:
        return `{self.major}.{self.minor}`

class Task:
    pub name: string
    pub priority: int32

    pub fn new(name: string, priority: int32):
        self.name = name
        self.priority = priority

    # The higher priority comes first, so the operands change places.
    pub fn compare(self, other: Self) -> int32:
        return other.priority.compare(self.priority)

    pub fn to_string(self) -> string:
        return self.name

fn largest[T: Comparable](values: list[T], first: T) -> T:
    let best = first
    for value in values:
        if value > best:
            best := value
    return best

fn main() -> None:
    let versions = [Version(1, 10), Version(1, 2), Version(0, 9)]
    versions.sort()
    print(versions)
    print(Version(1, 2) < Version(1, 10))
    print(Version(1, 0) <= Version(1, 5) < Version(2, 0))
    print(max(Version(1, 2), Version(1, 5)))

    # The sort is stable: tasks of one priority stay in the order they had.
    let tasks = [Task('sweep', 1), Task('cook', 3), Task('shop', 3), Task('rest', 1)]
    tasks.sort()
    print(tasks)

    # The first parts of two tuples that differ decide.
    print((1, 'b') < (1, 'c'))
    let releases = [(Version(2, 0), 'beta'), (Version(1, 0), 'final'), (Version(2, 0), 'alpha')]
    releases.sort()
    print(releases)

    # The built-in types have the method too.
    print(largest([3, 1, 2], 0))
    print(largest(['pear', 'fig'], ''))
    print(largest(versions, Version(0, 0)))
