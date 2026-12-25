# The protocols, the error of an iterator, and the enum of `map.contains`, that every program sees without an import.
#
# The compiler connects them with its built-in functions. The built-in types
# conform to them as docs/proposals/058-core-protocols.md says.
module std.language.core

# string(x), print(x), and `{x}` give the text of a value. A type without this
# method has a text too, which the compiler writes.
export protocol Stringable:
    fn to_string(self) -> string

# len(x) gives the number of elements.
export protocol Sized:
    fn len(self) -> int64

# a == b, a != b, x in list and list.contains(x) compare with it.
export protocol Equatable:
    fn equals(self, other: Self) -> bool

# hash(x), the elements of a set and the keys of a map. Equal values have equal hashes.
export protocol Hashable(Equatable):
    fn hash(self) -> int64

# a < b, a <= b, a > b, a >= b, min(a, b), max(a, b) and list.sort() order with it. The result is
# negative when self comes before other, zero when they are equal in order, and positive after it.
export protocol Comparable:
    fn compare(self, other: Self) -> int32

# a + b and a += b. Both values and the result have one type.
export protocol Addable:
    fn add(self, other: Self) -> Self

# a - b and a -= b.
export protocol Subtractable:
    fn subtract(self, other: Self) -> Self

# a * b and a *= b. For two matrices, element by element.
export protocol Multipliable:
    fn multiply(self, other: Self) -> Self

# a / b and a /= b. An integer does not have it, because 7 / 2 is a float.
export protocol Divisible:
    fn divide(self, other: Self) -> Self

# -a
export protocol Negatable:
    fn negate(self) -> Self

# What a function that can fail in several ways returns: Result[T, Error]. `try` converts the errors to it, and
# `error is IoError` or a match finds the type again.
export protocol Error:
    message: string

# Why an iterator ended before its last value. `code` is a fixed word, such as `source_mutated`, `closed`, or `csv`.
export record PipelineError:
    code: string
    message: string

# What m.contains(value, by=...) searches: the keys of the map, or its values.
export enum MapPart:
    Key
    Value

# A value that has to be closed, such as a File. The close can write what is left, so it can block and fail.
export protocol Closeable[E]:
    fn close(self) -> Result[None, E] & {Blocking}

# T.default() gives the value that a type starts with: 0, '', an empty list.
export protocol Default:
    static fn default() -> Self

# T.parse(text) gives the value that a text holds, or why it holds none.
export protocol Parsable:
    static fn parse(text: string) -> Result[Self, string]

# The first and the last value of a type in its order. No value of the type is outside of them.
export protocol Bounded:
    static fn lowest() -> Self
    static fn highest() -> Self

# clone(x) gives a value that shares nothing that can change with x.
export protocol Cloneable:
    fn clone(self) -> Self

# for x in value, iter(value), the stages of a pipeline, and [...value] pull from this iterator.
export protocol Iterable[T]:
    fn iter(self) -> Iterator[T]

# reversed(value) gives the elements from the last to the first.
export protocol Reversible[T]:
    fn reversed(self) -> Iterator[T]

# x in value and x not in value.
export protocol Container[T]:
    fn contains(self, value: T) -> bool

# The element at an index, from 0. Sigil has no index syntax.
export protocol Indexable[T]:
    fn get(self, index: int64) -> T

export protocol Collection[T](Sized, Iterable[T], Container[T]):
    pass

export protocol Sequence[T](Collection[T], Reversible[T], Indexable[T]):
    pass
