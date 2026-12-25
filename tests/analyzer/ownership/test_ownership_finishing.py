"""What ends a value: methods, overrides, protocols, functions, std and C. docs/examples/04-expert/23-linear-types.sl."""

from pathlib import Path

import pytest

from src.module_compiler import analyze_module_graph
from src.module_graph import load_module_graph
from tests.analyzer.ownership.programs import errors, parsed

CLASSES = """\
abstract class Base:
    @finishes
    pub fn end(self) -> None:
        ...

    pub fn go(self) -> None:
        print(1)

class Child(Base):
    pub override fn end(self) -> None:
        print(1)

class Grandchild(Child):
    pub n: int32 = 0

protocol Ender:
    @finishes
    fn end(self) -> None

class Holder[X]:
    pub x: X

    fn new(x: X):
        self.x = x

    @finishes
    pub fn end(self) -> X:
        return self.x

"""


def messages(source: str) -> list[str]:
    return [error.message for error in errors(source)]


@pytest.mark.parametrize("value", ["Child()", "Grandchild()", "Holder(1)"])
def test_an_inherited_method_ends_the_object(value: str) -> None:
    source = f"{CLASSES}fn f() -> None:\n    linear let a = {value}\n    a.end()\n"
    assert messages(source) == []
    assert messages(source + "    a.end()\n") == ["`a` was finished by `end` above"]


@pytest.mark.parametrize("header", ["f(e: Ender)", "f[E: Ender](e: E)"])
def test_a_protocol_marks_the_method_of_its_values(header: str) -> None:
    source = f"{CLASSES}fn {header} -> None:\n    linear let a = e\n"
    assert messages(source) == ["`a` is not finished at the end of `f`"]
    assert messages(source + "    a.end()\n") == []


def test_an_override_does_not_add_the_mark() -> None:
    source = (
        "class A:\n    pub fn end(self) -> None:\n        print(1)\n\n"
        "class B(A):\n    @finishes\n    pub override fn end(self) -> None:\n        print(1)\n"
    )
    (error,) = errors(source)
    assert (error.line, error.code) == (7, "E0377")
    assert error.message == "Override 'end' has @finishes, and the method that it replaces does not"


@pytest.mark.parametrize("call", ["end(1, a)", "end[list[int32]](1, a)", "end(x = a, n = 1)"])
def test_a_generic_function_ends_the_argument_it_names(call: str) -> None:
    source = (
        "@finishes(x)\nfn end[X](n: int32, x: X) -> None:\n    print(n)\n\n"
        f"fn f() -> None:\n    linear let a = [1]\n    {call}\n"
    )
    assert messages(source) == []
    assert messages(source + "    print(a)\n") == ["`a` was finished by `end` above"]


@pytest.mark.parametrize("call", ["a |> drop", "a |> drop(2)", "drop(a, 2)"])
def test_a_pipe_ends_its_value(call: str) -> None:
    source = (
        "@finishes(x)\nfn drop(x: string, n: int32 = 1) -> None:\n    print(n)\n\n"
        f"fn f() -> None:\n    linear let a = 'a'\n    {call}\n"
    )
    assert messages(source) == []
    assert messages(source + "    print(a)\n") == ["`a` was finished by `drop` above"]


def test_the_mark_is_not_part_of_a_function_value() -> None:
    source = (
        "@finishes(x)\nfn drop(x: string) -> None:\n    print(x)\n\n"
        "fn f() -> None:\n    let other = drop\n    linear let a = 'a'\n    other(a)\n"
    )
    assert messages(source) == ["`a` is not finished at the end of `f`"]


def test_a_c_function_ends_a_pointer() -> None:
    source = (
        "extern 'C' fn malloc(size: int64) -> ptr[byte]\n"
        "@finishes(p)\nextern 'C' fn free(p: ptr[byte]) -> None\n\n"
        "fn f() -> None:\n    unsafe:\n        linear let a = malloc(1)\n"
    )
    (error,) = errors(source)
    assert error.help == "Call `free`, return it, or store it in another value"
    assert messages(source + "    unsafe:\n        free(a)\n") == []
    assert messages(source + "    unsafe:\n        free(a)\n        free(a)\n") == ["`a` was finished by `free` above"]


@pytest.mark.parametrize(
    ("kind", "value", "expected"),
    [
        (
            "string",
            "'a'",
            "Nothing with @finishes ends a value of string, so a plain `let` fits; or return it or store it",
        ),
        (
            "Union[Child, int32]",
            "1",
            "Use a plain `let`, and a `match` that passes the value to a function which declares it `linear`",
        ),
        (
            "Option[Child]",
            "None",
            "Call `?.end`. Or use a plain `let`, and a `match` that passes the value to a function which declares it "
            "`linear`",
        ),
    ],
)
def test_the_help_for_a_value_that_no_method_ends(kind: str, value: str, expected: str) -> None:
    (error,) = errors(f"{CLASSES}fn f() -> None:\n    linear let a: {kind} = {value}\n")
    assert error.help == expected


def test_an_option_follows_the_help() -> None:
    source = (
        f"{CLASSES}fn end(given: Child) -> None:\n    linear let a = given\n    a.end()\n\n"
        "fn f(found: Option[Child]) -> None:\n    match found:\n        None => print(0)\n        a: Child => end(a)\n\n"
        "fn g(found: Option[Child]) -> None:\n    linear let a = found\n    a?.end()\n"
    )
    assert messages(source) == []


@pytest.mark.parametrize(
    ("kind", "body", "expected"),
    [
        (
            "Option[Child]",
            "match a:\n        b: Child => print(1)\n        None => print(0)",
            "Call `?.end`. Or use a plain `let`, and a `match` that passes the value to a function which declares it "
            "`{word}`",
        ),
        (
            "Union[Child, int32]",
            "match a:\n        b: Child => print(1)\n        _ => print(0)",
            "Use a plain `let`, and a `match` that passes the value to a function which declares it `{word}`",
        ),
        ("Child", "let b = a", "Use `a` itself: this value has one name"),
    ],
)
@pytest.mark.parametrize("word", ["linear", "affine"])
def test_the_help_for_a_second_name(word: str, kind: str, body: str, expected: str) -> None:
    (error,) = errors(f"{CLASSES}fn f(given: {kind}) -> None:\n    {word} let a = given\n    {body}\n")
    assert (error.message, error.help) == (f"`a` is {word} and cannot have a second name", expected.format(word=word))


def test_a_class_gets_the_value_from_a_function() -> None:
    source = (
        f"{CLASSES}class Log:\n    child: Child\n\n    fn new(child: Child):\n        self.child = child\n\n"
        "@finishes(child)\nfn logged(child: Child) -> Log:\n    return Log(child)\n\n"
        "fn f() -> None:\n    linear let a = Child()\n    let log = "
    )
    (error,) = errors(source + "Log(a)\n")
    assert error.help == (
        "Call `end` or `logged`, return it, or store it in another value. "
        "To give it to Log, call a function with @finishes(a) that returns `Log(a)`"
    )
    assert messages(source + "logged(a)\n") == []


def test_an_async_method_ends_the_object_when_it_runs() -> None:
    source = (
        "class T:\n    @finishes\n    pub async fn end(self) -> None:\n        print(1)\n\n"
        "async fn f() -> None:\n    linear let a = T()\n"
    )
    assert messages(source + "    await a.end()\n") == []
    assert messages(source + "    let task = spawn(a.end())\n    await task\n") == []
    assert messages(source + "    let task = a.end()\n    await task\n") == [
        "`a` is finished by `end` only when the call runs: write `await` or `spawn` before the call"
    ]


def test_methods_and_tests_are_checked() -> None:
    declared = (
        "class T:\n    @finishes\n    pub fn end(self) -> None:\n        print(1)\n\n"
        "    pub fn go(self) -> None:\n        linear let other = T()\n"
    )
    assert messages(declared) == ["`other` is not finished at the end of `go`"]
    assert messages("test 'one':\n    linear let a = [1]\n    print(a)\n") == [
        "`a` is not finished at the end of `test 'one'`"
    ]


@pytest.mark.parametrize("word", ["linear", "affine"])
def test_a_module_variable_is_rejected(word: str) -> None:
    (error,) = errors(f"{word} let a = [1]\n\nfn main() -> None:\n    print(a)\n")
    assert (error.line, error.code) == (1, "E0371")
    assert error.message == f"'{word}' needs a function, and 'a' is a variable of the module"


def test_a_name_that_a_try_block_hides_keeps_its_name_in_the_error() -> None:
    source = (
        "fn f() -> Result[None, string]:\n    let a = 1\n    try:\n        linear let a = [1]\n        print(a)\n"
        "    finally:\n        print(a)\n    return Ok(None)\n"
    )
    (error,) = errors(source)
    assert error.message == "`a` is not finished at the end of its block"
    assert error.note == "`a` is declared on line 4"


# Programs that import modules.


def checked(tmp_path: Path, source: str, **modules: str) -> list[str]:
    for name, text in modules.items():
        (tmp_path / f"{name}.sl").write_text(text)
    program = tmp_path / "main.sl"
    program.write_text(source)
    try:
        analyze_module_graph(load_module_graph(program, parsed(source)))
    except ExceptionGroup as group:
        return [getattr(error, "message", str(error)) for error in group.exceptions]
    return []


def test_the_marks_of_a_module(tmp_path: Path) -> None:
    module = (
        "module res\n\nexport class Res:\n    @finishes\n    pub fn end(self) -> None:\n        print('end')\n\n"
        "@finishes(r)\nexport fn release(r: Res) -> None:\n    print('released')\n"
    )
    source = (
        "import res\nfrom res import Res, release\n\nclass Sub(Res):\n    pub m: int32 = 0\n\nfn main() -> None:\n"
        "    linear let a = Sub()\n    a.end()\n    linear let b = Res()\n    res.release(b)\n"
        "    linear let c = Res()\n    release(c)\n"
    )
    assert checked(tmp_path, source, res=module) == []
    assert checked(tmp_path, source + "    release(b)\n", res=module) == ["`b` was finished by `release` above"]


def test_the_close_method_of_a_file(tmp_path: Path) -> None:
    source = (
        "import std.files.fs as fs\nfrom std.files.io import IoError\n\nfn main() -> Result[None, IoError]:\n"
        "    affine let file = try fs.create('a')\n    try file.write('x')\n    try file.close()\n"
    )
    assert checked(tmp_path, source + "    return Ok(None)\n") == []
    assert checked(tmp_path, source + "    return file.write('y')\n") == ["`file` was finished by `close` above"]


@pytest.mark.parametrize(
    ("domain", "module", "error", "kind", "close"),
    [
        ("network", "net", "NetError", "TcpStream", "await net.close(s)"),
        ("system", "process", "ProcessError", "Pipe", "await process.close(s)"),
        ("system", "process", "ProcessError", "Pipe", "await s |> process.close()"),
    ],
)
def test_the_close_functions_of_std(
    tmp_path: Path, domain: str, module: str, error: str, kind: str, close: str
) -> None:
    source = (
        f"import std.{domain}.{module} as {module}\nfrom std.{domain}.{module} import {error}, {kind}\n\n"
        f"async fn f(given: {kind}) -> Result[None, {error}]:\n    linear let s = given\n"
    )
    main = "\nfn main() -> None:\n    print(1)\n"
    assert checked(tmp_path, f"{source}    return {close}\n{main}") == []
    used = f"{source}    try {close}\n    return await {module}.write(s, [])\n{main}"
    assert checked(tmp_path, used) == ["`s` was finished by `close` above"]


def test_stop_ends_a_listener(tmp_path: Path) -> None:
    source = (
        "import std.network.net as net\nfrom std.network.net import NetError\n\nasync fn main() -> Result[None, NetError]:\n"
        "    linear let server = try await net.listen('localhost', 0)\n    print(net.port(server))\n"
    )
    end = "    return Ok(None)\n"
    assert checked(tmp_path, f"{source}    net.stop(server)\n{end}") == []
    assert checked(tmp_path, f"{source}    server |> net.stop()\n{end}") == []
    assert checked(tmp_path, source + end) == ["`server` is not finished when this `return` leaves the function"]
    again = f"{source}    net.stop(server)\n    print(net.port(server))\n{end}"
    assert checked(tmp_path, again) == ["`server` was finished by `stop` above"]


def test_exit_ends_every_obligation(tmp_path: Path) -> None:
    source = (
        "from std.system.process import exit\n\nfn f(stop: bool) -> list[int32]:\n    linear let a = [1]\n"
        "    if stop:\n        exit(1)\n    return a\n\nfn main() -> None:\n    print(f(false))\n"
    )
    assert checked(tmp_path, source) == []


@pytest.mark.parametrize(
    "header",
    [
        "fn f(made: Port) -> None:\n    linear let a: Port = made\n",
        "fn f[T: Port](made: T) -> None:\n    linear let a = made\n",
        "fn f[T: Named & Ender](made: T) -> None:\n    linear let a = made\n",
    ],
)
def test_a_parent_protocol_or_one_of_several_bounds_gives_the_mark(header: str) -> None:
    protocols = "protocol Named:\n    fn name(self) -> string\n\nprotocol Port(Ender, Named):\n    ...\n\n"
    source = f"{CLASSES}{protocols}{header}    print(a.name())\n"
    assert messages(f"{source}    a.end()\n") == []
    assert messages(source) == ["`a` is not finished at the end of `f`"]


ONCE = """\
class Tx:
    pub fn add(self, n: int32) -> int32:
        return n

    @finishes
    pub fn end(self, n: int32) -> int32:
        return n

    @finishes
    pub fn any_of(self, n: any[int32]) -> bool:
        return n == 1

@finishes(tx)
fn done[X](tx: X, n: int32) -> int32:
    return n

fn sum(a: int32, b: int32) -> int32:
    return a + b

fn f() -> None:
    {word} let tx = Tx()
    let few = any(1, 2)
    print({call})
"""


@pytest.mark.parametrize("word", ["linear", "affine"])
@pytest.mark.parametrize(
    ("call", "name"),
    [
        ("tx.end(few)", "end"),
        ("tx.end(n = all(any(1, 2), any(3, 4)))", "end"),
        ("few |> tx.end", "end"),
        ("done(tx, few)", "done"),
        ("done(n = few, tx = tx)", "done"),
        ("tx |> done(few)", "done"),
        ("sum(done(tx, few), 1)", "done"),
    ],
)
def test_a_call_for_each_member_of_a_junction_cannot_end_a_variable(word: str, call: str, name: str) -> None:
    (error,) = errors(ONCE.replace("{word}", word).replace("{call}", call))
    assert (error.line, error.code) == (23, "E0395")
    assert error.message == f"`tx` would be finished by `{name}` once for each member of the junction"
    assert error.help == (
        f"Evaluate the junction first, or loop over its values, and then call `{name}` with one value"
    )


@pytest.mark.parametrize("call", ["tx.any_of(few)", "sum(tx.end(1), few)", "sum(tx.add(few), tx.end(1))"])
def test_a_call_that_runs_once_beside_a_junction_ends_the_variable(call: str) -> None:
    assert messages(ONCE.replace("{word}", "linear").replace("{call}", call)) == []
