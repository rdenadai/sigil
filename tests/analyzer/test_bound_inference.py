"""Type parameters that a call finds through the bound of another one."""

import pytest

from tests.analyzer.test_core_protocols import analyze, failure

# Coverage: docs/examples/03-advanced/16h-iterable.sl

SOURCE = """
protocol Source[T]:
    fn pull(self) -> T

protocol Sink[T]:
    fn push(self, value: T) -> None

protocol Pipe[A, B](Sink[A], Source[B]):
    fn size(self) -> int64

class Words:
    pub fn pull(self) -> string:
        return 'a'

class Box[T]:
    pub held: T
    pub fn new(held: T):
        self.held = held
    pub fn pull(self) -> T:
        return self.held
    pub fn push(self, value: T) -> None:
        self.held := value

class Boxes(Box[list[int32]]):
    pub fn size(self) -> int64:
        return 1

"""


@pytest.mark.parametrize(
    ("declaration", "call", "kind"),
    [
        ("fn use[E, T: Source[E]](of: T) -> Option[E]:", "use(Words())", "string"),
        ("fn use[T: Source[E], E](of: T) -> Option[E]:", "use(Words())", "string"),
        ("fn use[E](of: Source[E]) -> Option[E]:", "use(Words())", "string"),
        ("fn use[E, T: Source[list[E]]](of: T) -> Option[E]:", "use(Box([1]))", "int32"),
        ("fn use[E, T: Source[E]](of: T) -> Option[E]:", "use(Box(1.5))", "float32"),
        ("fn use[E, T: Source[E]](of: T) -> Option[E]:", "use(Boxes([1]))", "list[int32]"),
        ("fn use[E, F, T: Pipe[F, E]](of: T) -> Option[E]:", "use(Boxes([1]))", "list[int32]"),
        ("fn use[E, T: Source[E] & Sink[E]](of: T) -> Option[E]:", "use(Box('a'))", "string"),
        ("fn use[E, S: Source[E], T: Source[S]](of: T) -> Option[E]:", "use(Box(Words()))", "string"),
        (
            "fn use[E, T: Source[E]](of: T, change: Callable[E, E]) -> Option[E]:",
            "use(Words(), lambda v => v)",
            "string",
        ),
        ("fn use[E, T: Source[E]](of: T, one: E) -> Option[E]:", "use(Words(), 'b')", "string"),
    ],
)
def test_a_bound_gives_the_type(declaration: str, call: str, kind: str) -> None:
    body = f"{SOURCE}{declaration}\n    return None\n\nfn main() -> None:\n    let found"
    analyze(f"{body}: Option[{kind}] = {call}\n")
    wrong = "bool" if kind != "bool" else "string"
    error = failure(f"{body} = {call}\n    let other: Option[{wrong}] = found\n")
    assert (error.code, error.message) == ("E0300", f"Cannot assign Option[{kind}] to Option[{wrong}]")


def test_a_generic_function_gives_its_own_bound() -> None:
    analyze(
        SOURCE
        + """
fn use[E, T: Source[E]](of: T) -> E:
    return of.pull()

fn bound[E, T: Source[E]](of: T) -> E:
    return use(of)

fn value[E](of: Source[E]) -> E:
    return use(of)

class Holder[E, T: Source[E]]:
    pub of: T
    pub fn new(of: T):
        self.of = of
    pub fn pull(self) -> E:
        return self.of.pull()

fn main() -> None:
    let one: string = bound(Words())
    let two: string = value(Words())
    let three: string = Holder(Words()).pull()
"""
    )


@pytest.mark.parametrize("bound", ["Source[E]", "Source[E] & Sink[E]", "Sink[E] & Source[E]"])
def test_a_type_without_the_bound_is_named(bound: str) -> None:
    error = failure(
        SOURCE + f"fn use[E, T: {bound}](of: T) -> None:\n    let done = true\n\nfn main() -> None:\n    use(1)\n"
    )
    assert (error.code, error.message) == ("E0373", "Could not infer type parameter 'E'")
    assert error.note == f"'E' comes from the bound `{bound}` of 'T', and int32 does not satisfy it"


def test_an_argument_decides_before_the_bound() -> None:
    source = SOURCE + "fn use[E, T: Source[E]](of: T, one: E) -> None:\n    let done = true\n\nfn main() -> None:\n"
    error = failure(source + "    use(Words(), 1)\n")
    assert (error.code, error.message) == ("E0304", "Protocol 'Source' method 'pull' has incompatible signature")
