"""Classes and their members are visible in every function and method, whatever the order of the declarations."""

import pytest

from src.analyzer import SemanticAnalyzer
from src.analyzer.schema import SemanticError, SemanticExceptionGroup
from src.lexer import Lexer
from src.parser import Parser


def analyze(source: str):
    return SemanticAnalyzer(Parser(Lexer("order.sl", source.splitlines()).tokenize()).parse()).analyze()


def codes(source: str) -> list[str | None]:
    with pytest.raises((SemanticError, SemanticExceptionGroup)) as caught:
        analyze(source)
    error = caught.value
    return [item.code for item in error.exceptions] if isinstance(error, SemanticExceptionGroup) else [error.code]


@pytest.mark.parametrize(
    "methods",
    [
        pytest.param(
            """    fn new():
        print(self.count())

    fn count(self) -> int64:
        return 1
""",
            id="constructor",
        ),
        pytest.param(
            """    fn size() -> int64:
        return self.count()

    fn count() -> int64:
        return self.n
""",
            id="implicit_self",
        ),
        pytest.param(
            """    static fn four() -> int64:
        return Holder.two() * 2

    static fn two() -> int64:
        return 2
""",
            id="static",
        ),
        pytest.param(
            """    fn text(self) -> string:
        return self.same('a')

    fn same[T](self, value: T) -> T:
        return value
""",
            id="generic_method",
        ),
        pytest.param(
            """    async fn total(self) -> int64:
        return await self.part()

    async fn part(self) -> int64:
        return self.n
""",
            id="async",
        ),
        pytest.param(
            """    fn items(self) -> Iterator[int64]:
        yield from self.more()

    fn more(self) -> Iterator[int64]:
        yield self.n
""",
            id="generator",
        ),
    ],
)
def test_a_method_can_call_a_later_method(methods: str) -> None:
    # docs/examples/02-intermediate/11-classes.sl
    analyze(f"class Holder:\n    n: int64 = 0\n\n{methods}\nfn main() -> None:\n    print('ok')\n")


def test_a_field_may_follow_the_methods() -> None:
    analyze(
        """class Holder:
    fn new(n: int64):
        self.n = n

    n: int64

fn main() -> None:
    print(Holder(1).n)
"""
    )


def test_a_constructor_must_take_a_required_field_that_follows_it() -> None:
    assert codes(
        """class Holder:
    fn new():
        print('new')

    n: int64

fn main() -> None:
    print(Holder().n)
"""
    ) == ["E0378"]


READING = """    fn first(self) -> string:
        return self.second(2)

    fn second(self, left: int32) -> string:
        if left == 0:
            return self.read()
        return self.back(left - 1)

    fn back(self, left: int32) -> string:
        return self.second(left)

    fn read(self) -> string:
        return input()
"""


@pytest.mark.parametrize(
    ("members", "code"),
    [
        pytest.param(
            f"    async fn work(self) -> string:\n        return self.first()\n\n{READING}", "E0374", id="async"
        ),
        pytest.param(
            f"    fn items(self) -> Iterator[string]:\n        yield self.first()\n\n{READING}", "E0328", id="generator"
        ),
        pytest.param(
            """    async fn work(self) -> string:
        return self.read()

    fn read(self, line: string = input()) -> string:
        return line
""",
            "E0374",
            id="default",
        ),
        pytest.param(
            """    fn outer(self) -> int32:
        return self.inner()

    fn inner(self) -> int32 & {Ask}:
        return perform Ask.ask()
""",
            "E0375",
            id="declared_effect",
        ),
    ],
)
def test_a_forward_call_has_the_effects_of_its_method(members: str, code: str) -> None:
    source = f"""effect Ask:
    fn ask() -> int32:
        ...

class Reader:
{members}
fn main() -> None:
    print('ok')
"""
    assert codes(source) == [code]


def test_an_override_cannot_read_input_through_a_later_method() -> None:
    assert codes(
        """class Base:
    fn text(self) -> string:
        return 'base'

class Reader(Base):
    override fn text(self) -> string:
        return self.read()

    fn read(self) -> string:
        return input()

fn main() -> None:
    print('ok')
"""
    ) == ["E0375"]


LATER = """class Later:
    pub n: int32
    pub grid: array[int32, SIZE] = ![1, 2]

    fn new(n: int32):
        self.n = n

    fn get(self) -> int32:
        return self.n

    fn read(self) -> string:
        return input()

    fn wrong(self) -> int32:
        return 'text'
"""


@pytest.mark.parametrize(
    "user",
    [
        pytest.param("fn use() -> int32:\n    return Later(1).get() + Later(2).n\n", id="function"),
        pytest.param("class User:\n    fn use(self) -> int32:\n        return Later(1).get()\n", id="method"),
        pytest.param("class User:\n    held: Later = Later(1)\n", id="field"),
        pytest.param(
            """class User(Later):
    fn new():
        super(3)

    override fn get(self) -> int32:
        return super.get() + self.n
""",
            id="base",
        ),
        pytest.param(
            """protocol Getter:
    fn get(self) -> int32:
        ...

fn use() -> int32:
    let getter: Getter = Later(1)
    return getter.get()
""",
            id="protocol",
        ),
        pytest.param("fn use() -> int64:\n    return len(Later(1).grid)\n", id="array_length"),
    ],
)
def test_code_can_use_a_class_that_follows_it(user: str) -> None:
    later = LATER.replace("'text'", "1")
    analyze(f"const SIZE = 2\n\n{user}\n{later}\nfn main() -> None:\n    print('ok')\n")


def test_an_error_in_a_later_class_is_reported_once_at_its_place() -> None:
    later = LATER.replace("n: int32):", "n: Missing):")
    source = f"const SIZE = 2\n\nfn use(value: Later) -> int32:\n    return value.n\n\n{later}"

    with pytest.raises((SemanticError, SemanticExceptionGroup)) as caught:
        analyze(f"{source}\nfn main() -> None:\n    print('ok')\n")

    assert isinstance(caught.value, SemanticExceptionGroup)
    assert [(error.code, error.line) for error in caught.value.exceptions] == [("E0361", 10)]


def test_a_call_to_a_later_class_has_the_effects_of_its_method() -> None:
    later = LATER.replace("'text'", "1")
    source = "const SIZE = 2\n\nclass User:\n    async fn use(self) -> string:\n        return Later(1).read()\n"
    assert codes(f"{source}\n{later}\nfn main() -> None:\n    print('ok')\n") == ["E0374"]


def test_a_field_initializer_does_not_see_later_fields() -> None:
    assert codes(
        """class Pair:
    first: int32 = self.second
    second: int32 = 1

fn main() -> None:
    print('ok')
"""
    ) == ["E0362"]


def test_a_class_cannot_declare_a_method_twice() -> None:
    assert codes(
        """class Holder:
    fn size(self) -> int32:
        return 1

    fn size(self, scale: int32) -> int32:
        return scale

fn main() -> None:
    print('ok')
"""
    ) == ["E0360"]


@pytest.mark.parametrize(
    ("members", "expected"),
    [
        pytest.param(
            """    first: string = 'first'

    fn get(self) -> string:
        return self.first

    copy: string = self.get()
""",
            [],
            id="above",
        ),
        pytest.param(
            "    copy: string = self.get()\n\n    fn get(self) -> string:\n        return self.name\n",
            ["E0362"],
            id="below",
        ),
        pytest.param(
            """    fn get(self) -> string:
        return self.last()

    copy: string = self.get()

    fn last(self) -> string:
        return self.name
""",
            ["E0367"],
            id="method_below_through_one_above",
        ),
        pytest.param(
            """    fn get(self) -> string:
        return self.last

    copy: string = self.get()
    last: string = 'last'
""",
            ["E0367"],
            id="field_below_through_a_method",
        ),
    ],
)
def test_a_field_initializer_uses_only_members_above_it(members: str, expected: list[str]) -> None:
    source = f"""class Holder:
    name: string

{members}
    fn new(name: string):
        self.name = name

fn main() -> None:
    print('ok')
"""
    if expected:
        assert codes(source) == expected
    else:
        analyze(source)
