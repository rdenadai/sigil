"""Programs with a `linear` or `affine` variable, and the one error that each must give."""

from typing import Any

from src.analyzer import SemanticAnalyzer
from src.analyzer.schema import SemanticError, SemanticExceptionGroup
from src.lexer import Lexer
from src.parser import Parser

# The line in the body, the code, and the message.
Expected = tuple[int, str, str] | None

DECLARATIONS = """\
class Tx:
    pub n: int32 = 0

    pub fn add(self, k: int32) -> Result[None, string]:
        self.n += k
        return Ok(None)

    pub fn rolled(self, k: int32) -> int32:
        return k

    @finishes
    pub fn commit(self) -> int32:
        return self.n

    @finishes
    pub fn rollback(self) -> int32:
        return 0

class Box:
    pub tx: Tx

    fn new(tx: Tx):
        self.tx = tx

fn look(tx: Tx) -> int32:
    return tx.n

fn two(tx: Tx, n: int32) -> int32:
    return tx.n + n

@finishes(tx)
fn ended(tx: Tx) -> Tx:
    return Tx()

@finishes(tx)
fn boxed(tx: Tx) -> Box:
    return Box(tx)

@finishes(size)
fn spent(size: int32) -> int32:
    return size

@finishes(items)
fn clear(items: list[int32]) -> int32:
    return 0

@finishes(tx)
fn drop(tx: Tx, why: string = '') -> None:
    print(why)

effect Ask:
    fn ask(q: string) -> int32:
        ...

effect Tell:
    fn tell() -> int32:
        ...

fn asks() -> int32 & {Ask}:
    return perform Ask.ask('x')

fn may() -> Result[int32, string]:
    return Ok(1)

"""


def parsed(source: str) -> dict[str, Any]:
    return Parser(Lexer(filename="test.sl", lines=source.splitlines()).tokenize()).parse()


def errors(source: str) -> list[SemanticError]:
    try:
        SemanticAnalyzer(parsed(source)).analyze()
    except SemanticExceptionGroup as group:
        return [error for error in group.exceptions if isinstance(error, SemanticError)]
    except SemanticError as error:
        return [error]
    return []


def check(signature: str, body: str, expected: Expected) -> None:
    before = DECLARATIONS + f"fn f{signature}:\n"
    found = errors(before + "".join(f"    {line}\n" for line in body.splitlines()))
    offset = before.count("\n")
    assert [((error.line or 0) - offset, error.code, error.message) for error in found] == (
        [expected] if expected is not None else []
    )
