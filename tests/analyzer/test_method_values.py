"""Methods without parentheses. Coverage program: docs/examples/02-intermediate/34-methods-as-values.sl."""

from __future__ import annotations

from pathlib import Path

import pytest

from src.analyzer.schema import SemanticError
from tests.cli.std_modules import analyze

HEAD = """
class User:
    pub age: int32 = 1
    names: list[string] = []
    handler: Option[Callable[string]] = None
    pub fn name(self) -> string:
        return 'Ana'
    pub fn is_ready(self) -> bool:
        return true
    pub fn greet(self, text: string) -> string:
        return text
    pub fn first[T](self, value: T) -> T:
        return value
    pub static fn make() -> User:
        return User()
    @finishes
    pub fn close(self) -> None:
        print('closed')

effect Log:
    fn log(text: string) -> None:
        ...

class Noisy:
    pub fn work(self) -> string & {Log}:
        perform Log.log('x')
        return ''

fn call(action: Callable[string]) -> string:
    return action()

"""


def found(tmp_path: Path, body: str, head: str = HEAD) -> SemanticError:
    lines = "".join(f"    {line}\n" for line in body.splitlines())
    with pytest.raises(ExceptionGroup) as caught:
        analyze(tmp_path, f"{head}fn main() -> None:\n    let user = User()\n{lines}")
    assert len(caught.value.exceptions) == 1, caught.value.exceptions
    error = caught.value.exceptions[0]
    assert isinstance(error, SemanticError)
    return error


@pytest.mark.parametrize(
    "body",
    [
        "print(user.name)",
        "print(`{user.name}`)",
        "let name: string = user.name",
        "print(user.name == 'Ana')",
        "print(user.name + '!')",
        "print(user.greet(user.name))",
        "user.name",
        "print(User().name)",
    ],
)
def test_forgotten_parentheses(tmp_path: Path, body: str) -> None:
    assert found(tmp_path, body).help in {"Did you mean `user.name()`?", "Did you mean `name()`?"}


@pytest.mark.parametrize("statement", ["if user.is_ready:", "loop user.is_ready:"])
def test_forgotten_parentheses_in_a_condition(tmp_path: Path, statement: str) -> None:
    error = found(tmp_path, f"{statement}\n    print(1)")
    assert "requires bool" in error.message
    assert error.help == "Did you mean `user.is_ready()`?"


@pytest.mark.parametrize("body", ["print(user.name.len())", "print(user.name.len)"])
def test_a_member_of_a_method_that_is_not_called(tmp_path: Path, body: str) -> None:
    error = found(tmp_path, body)
    assert (error.message, error.help) == ("The method 'name' is not called", "Did you mean `name()`?")


@pytest.mark.parametrize(
    ("body", "message"),
    [
        ("let close = user.close", "The method 'close' ends its object"),
        ("let make = user.make", "Method 'make' must be read on its class"),
        ("let name = User.name", "Method 'name' must be read on an instance of 'User'"),
        ("let first = user.first", "Cannot infer the type arguments of method 'first'"),
        ("user.name := user.name", "Unknown member 'name' on 'User'"),
        ("let missing = user.nome", "Unknown member 'nome' on 'User'"),
        ("let missing = ''.joined", "Unknown string member 'joined'"),
        ("print(call(user.is_ready))", "expects callable"),
        ("print(call(Noisy().work))", "expects callable"),
    ],
)
def test_methods_that_are_no_value(tmp_path: Path, body: str, message: str) -> None:
    error = found(tmp_path, body)
    assert message in error.message
    assert "Did you mean `" not in (error.help or "")


def test_a_private_method_is_a_value_only_in_its_module(tmp_path: Path) -> None:
    tools = "module tools\n\nexport class Tool:\n    fn hidden(self) -> string:\n        return ''\n"
    source = "import tools\n\nfn main() -> None:\n    let hidden = tools.Tool().hidden\n"
    with pytest.raises(ExceptionGroup, match="") as caught:
        analyze(tmp_path, source, tools=tools)
    assert "Cannot access private method 'hidden'" in str(caught.value.exceptions[0])
    own = tools.removeprefix("module tools\n\nexport ") + "\nfn main() -> None:\n    let hidden = Tool().hidden\n"
    analyze(tmp_path, own)


@pytest.mark.parametrize("value", ["self.name", "again.name", "self.friend().name"])
def test_self_cannot_be_remembered(tmp_path: Path, value: str) -> None:
    source = (
        "class User:\n    pub action: Option[Callable[string]] = None\n"
        "    pub fn name(self) -> string:\n        return ''\n"
        "    fn friend(self) -> User:\n        return self\n"
        f"    fn wire(self) -> None:\n        let again = self\n        self.action := {value}\n"
        "\nfn main() -> None:\n    print(1)\n"
    )
    with pytest.raises(ExceptionGroup) as caught:
        analyze(tmp_path, source)
    assert "'name' cannot be a value here: it would remember self" in str(caught.value.exceptions[0])


def test_a_part_of_self_that_cannot_hold_it_is_fine(tmp_path: Path) -> None:
    source = (
        "class User:\n    names: list[string] = []\n    pub fn adder(self) -> Callable[string, None]:\n"
        "        return self.names.append\n\nfn main() -> None:\n    print(1)\n"
    )
    analyze(tmp_path, source)


def test_a_pure_method_stays_pure(tmp_path: Path) -> None:
    source = """
class Sum:
    pub pure fn more(self, value: int64) -> int64:
        return value + 1
    pub fn loud(self, value: int64) -> int64:
        print(value)
        return value

pure fn change(value: int64, by: Callable[int64, int64] & {}) -> int64:
    return by(value)

fn main() -> None:
    print(change(1, Sum().more))
"""
    analyze(tmp_path, source)
    with pytest.raises(ExceptionGroup):
        analyze(tmp_path, source.replace("Sum().more", "Sum().loud"))
