"""A body that has more effects than its signature showed makes the module analyzed again.

Coverage: docs/examples/04-expert/20-effects.sl and docs/examples/04-expert/21-async-await.sl.
"""

import pytest

from src.analyzer import SemanticAnalyzer
from src.analyzer.effects.fixpoint import ast_restorer
from src.analyzer.schema import SemanticError, SemanticExceptionGroup
from src.lexer import Lexer
from src.parser import Parser


def parse(source: str):
    return Parser(Lexer("fixpoint.sl", source.splitlines()).tokenize()).parse()


def codes(source: str) -> list[str | None]:
    """The error codes of a program; a program without errors gives none."""
    try:
        SemanticAnalyzer(parse(source)).analyze()
    except SemanticExceptionGroup as error:
        return [item.code for item in error.exceptions]
    except SemanticError as error:
        return [error.code]
    return []


READER = """class Reader:
    n: int32 = 0

    fn read(self) -> string:
        return input()

    fn me(self) -> Reader:
        return self

"""

# Each body reads input through a receiver of another shape.
SHAPES = {
    "constructed": "return Reader().read()",
    "call_result": "return reader.me().read()",
    "local_result": "let own = reader.me()\n    return own.read()",
    "loop_variable": "for item in readers:\n        return item.read()\n    return ''",
    "tuple_binding": "let (first, second) = (reader.me(), 1)\n    return first.read()",
    "ternary": "let own = reader.n > 0 ? reader.me() : reader\n    return own.read()",
    "map_value": "let table = {'a': reader}\n    for value in table.values():\n        return value.read()\n    return ''",
    "option": "let own: Option[Reader] = reader\n    let found = own ?? reader.me()\n    return found.read()",
    "function_value": "let action = reader.n > 0 ? blocked : blocked\n    return action()",
    "function_in_list": "for action in [blocked]:\n        return action()\n    return ''",
}


@pytest.mark.parametrize("shape", SHAPES)
@pytest.mark.parametrize("kind", ["function", "method"])
def test_a_forward_call_sees_that_its_target_blocks(shape: str, kind: str) -> None:
    body = SHAPES[shape]
    if kind == "function":
        source = f"""async fn go(reader: Reader, readers: list[Reader]) -> string:
    return tail(reader, readers)

fn tail(reader: Reader, readers: list[Reader]) -> string:
    {body}
"""
    else:
        body = body.replace("\n", "\n    ")
        source = f"""class Caller:
    async fn go(self, reader: Reader, readers: list[Reader]) -> string:
        return self.tail(reader, readers)

    fn tail(self, reader: Reader, readers: list[Reader]) -> string:
        {body}
"""
    source += "\nfn blocked() -> string:\n    return input()\n\nfn main() -> None:\n    print('ok')\n"

    assert codes(READER + source) == ["E0374"]
    assert codes(READER + source.replace("async fn", "fn")) == []


def test_a_generator_cannot_block_through_a_self_parameter() -> None:
    assert codes(
        """class Source:
    fn items(self) -> Iterator[string]:
        yield self.mid(self)

    fn mid(self, other: Self) -> string:
        return other.read()

    fn read(self) -> string:
        return input()

fn main() -> None:
    print('ok')
"""
    ) == ["E0328"]


def test_a_protocol_value_cannot_hide_that_a_method_blocks() -> None:
    source = """protocol Named:
    fn name(self) -> string:
        ...

fn use() -> string:
    let named: Named = Late()
    return named.name()

class Late:
    n: int32 = 0

    fn name(self) -> string:
        for item in [Reader()]:
            return item.read()
        return ''

fn main() -> None:
    print(use())
"""
    assert codes(READER + source)[0] == "E0305"


@pytest.mark.parametrize(
    "use",
    [
        pytest.param("fn use(value: int32 = Asker().ask()) -> int32:\n    return value\n", id="default"),
        pytest.param("fn use() -> int32:\n    return Late().value\n", id="initializer"),
    ],
)
def test_an_omitted_value_cannot_hide_an_undeclared_effect(use: str) -> None:
    source = f"""effect Ask:
    fn ask() -> int32:
        ...

fn caller() -> int32:
    return use()

{use}
class Late:
    pub value: int32 = Asker().ask()

class Asker:
    n: int32 = 0

    fn ask(self) -> int32 & {{Ask}}:
        return perform Ask.ask()

fn main() -> None:
    print('ok')
"""
    assert codes(source)[0] == "E0375"


@pytest.mark.parametrize("read", ["Reader().read()", "self.first().read()"])
def test_an_override_before_its_base_may_block_like_the_base(read: str) -> None:
    source = f"""class Sub(Base):
    override fn text(self) -> string:
        return {read}

class Base:
    fn text(self) -> string:
        return {read}

    fn first(self) -> Reader:
        return Reader()

fn main() -> None:
    print(Sub().text())
"""
    assert codes(READER + source) == []


def test_a_long_chain_needs_two_analyses(monkeypatch: pytest.MonkeyPatch) -> None:
    analyses = []
    analyze_module = SemanticAnalyzer._analyze_module

    def counted(self):
        analyses.append(self)
        return analyze_module(self)

    monkeypatch.setattr(SemanticAnalyzer, "_analyze_module", counted)
    steps = "".join(
        f"    fn step{index}(self) -> string:\n"
        f"        for item in [self]:\n            return item.step{index + 1}()\n        return ''\n\n"
        for index in range(40)
    )
    source = f"""class Chain:
    n: int32 = 0

    async fn go(self) -> string:
        return self.step0()

{steps}    fn step40(self) -> string:
        return input()

fn main() -> None:
    print('ok')
"""
    assert codes(source) == ["E0374"]
    assert len(analyses) == 2


def test_the_restorer_puts_back_what_the_analysis_changed() -> None:
    ast = parse(READER + "fn main() -> None:\n    let small: int64 = 1\n    print(`{small} {Reader().me().n}`)\n")
    before = repr(ast["body"])
    restore = ast_restorer(ast)

    SemanticAnalyzer(ast).analyze()
    assert repr(ast["body"]) != before
    restore()

    assert repr(ast["body"]) == before


GROWING = (
    READER
    + """fn first(readers: list[Reader]) -> string:
    for item in readers:
        return item.read()
    return ''

class Item:
    pub n: int32 = 7

class Special(Item):
    pub m: int32 = 5

class Box[T]:
    pub value: T

    fn new(value: T):
        self.value = value

    pub static fn make(value: T) -> Box[T]:
        return Box[T](value)

fn main() -> None:
    print(first([]))
"""
)


def test_a_second_analysis_accepts_a_static_call_on_a_generic_class() -> None:
    # The first analysis makes the call share its metadata with another node.
    assert codes(GROWING + "    print(Box[Item].make(Item()).value.n)\n") == []


def test_a_second_analysis_repeats_an_error_reported_once_per_type() -> None:
    assert codes(GROWING + "    let value: Union[Item, Special] = Special()\n    print(1)\n") == ["E0325"]
