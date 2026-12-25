"""The protocols that every program sees, and which values have a text."""

from textwrap import dedent

import pytest

from src.analyzer import SemanticAnalyzer
from src.analyzer.schema import SemanticError, SemanticExceptionGroup
from src.lexer import Lexer
from src.parser import Parser
from tests.cli.std_modules import analyze as analyze_modules

# Coverage: docs/examples/03-advanced/16e-text-of-values.sl

SIGNATURE = "Declare it as `fn to_string(self) -> string`"
WRONG = """
class Wrong:
    pub fn to_string(self, digits: int32) -> string:
        return 'text'
"""
NOISY = """
effect Log:
    fn log(text: string) -> None:
        ...
class Noisy:
    pub fn to_string(self) -> string & {Log}:
        perform Log.log('noisy')
        return 'text'
"""


def analyze(source: str):
    lines = dedent(source).strip().splitlines()
    return SemanticAnalyzer(Parser(Lexer("text.sl", lines).tokenize(), lines).parse()).analyze()


def failure(source: str) -> SemanticError:
    with pytest.raises((SemanticError, SemanticExceptionGroup)) as caught:
        analyze(source)
    [error] = getattr(caught.value, "exceptions", [caught.value])
    return error


def check(source: str, code: str, position: tuple[int, int], message: str, note: str | None, help: str | None) -> None:
    error = failure(source)
    assert (error.code, (error.line, error.column), error.message) == (code, position, message)
    assert (error.note, error.help) == (note, help)


@pytest.mark.parametrize(
    ("statement", "code", "message"),
    [
        ("print(Wrong())", "E0307", "print does not support argument type 'Wrong'"),
        ("print([Wrong()])", "E0307", "print does not support argument type 'list[Wrong]'"),
        ("string(Wrong())", "E0300", "Cannot cast Wrong to string"),
        ("`{Wrong()}`", "E0300", "string interpolation does not support value type Wrong"),
    ],
)
def test_a_method_with_another_signature_gives_no_text(statement: str, code: str, message: str) -> None:
    error = failure(f"{WRONG}\nfn main() -> None:\n    {statement}\n")
    assert (error.code, error.message, error.line) == (code, message, 6)
    assert error.note == "'Wrong.to_string' does not have the signature of a text method"
    assert error.help == SIGNATURE


@pytest.mark.parametrize("statement", ["print([noisy])", "string((noisy, 1))", "`{[noisy]}`"])
def test_a_method_with_an_effect_gives_no_text_inside_another_value(statement: str) -> None:
    error = failure(f"{NOISY}\nfn work() -> None & {{Log}}:\n    let noisy = Noisy()\n    {statement}\n")
    assert error.note == "'Noisy.to_string' performs Log: only a variable of that type has a text"
    assert error.line == 11


def test_a_method_with_an_effect_needs_a_named_value() -> None:
    check(
        f"{NOISY}\nfn work() -> None & {{Log}}:\n    print(Noisy())\n",
        "E0307",
        (10, 11),
        "'Noisy.to_string' performs Log, so its value needs a name",
        None,
        "Assign the value to a variable first",
    )


@pytest.mark.parametrize("statement", ["print(noisy)", "let text = string(noisy)", "let text = `{noisy}`"])
def test_the_effect_of_a_text_belongs_to_the_function(statement: str) -> None:
    error = failure(f"{NOISY}\nfn main() -> None:\n    let noisy = Noisy()\n    {statement}\n")
    assert (error.code, error.message, error.line) == ("E0375", "Unhandled effect 'Log'", 11)


@pytest.mark.parametrize(
    ("statement", "blocks"),
    [("return string(value)", True), ("print(value)\n    return ''", True), ("return ''", False)],
)
def test_the_text_of_a_blocking_method_blocks(statement: str, blocks: bool) -> None:
    source = f"""
class Reader:
    fn to_string(self) -> string:
        return input()
fn render(value: Reader) -> string:
    {statement}
fn main() -> None:
    let callback: Callable[Reader, string] = render
"""
    if blocks:
        assert "cannot assign" in failure(source).message.lower()
    else:
        analyze(source)


@pytest.mark.parametrize("value", ["done", "[done]", "(1, done)", "iter([1])", "range(3)"])
def test_values_that_only_do_something_have_no_text(value: str) -> None:
    error = failure(f"fn done() -> None:\n    return\nfn main() -> None:\n    string({value})\n")
    assert (error.code, error.line, error.column) == ("E0300", 4, 5)
    assert str(error.note).endswith("no text")


def test_a_call_without_a_value_has_no_text() -> None:
    check(
        "fn done() -> None:\n    return\nfn main() -> None:\n    string(done())\n",
        "E0300",
        (4, 5),
        "Cannot cast none to string",
        "A call that returns None gives no value",
        None,
    )


@pytest.mark.parametrize(
    ("text", "code", "message"),
    [
        ("string([value])", "E0300", "Cannot cast list[done] to string"),
        ("[value].to_string()", "E0307", "Type 'list[done]' has no text"),
    ],
)
def test_a_generic_body_is_checked_for_each_type(text: str, code: str, message: str) -> None:
    source = f"""
fn text[T](value: T) -> string:
    return {text}
fn done() -> None:
    return
fn main() -> None:
    text(1)
    text(done)
"""
    check(source, code, (7, 5), message, "A function has no text", None)


@pytest.mark.parametrize(
    ("bound", "argument", "message"),
    [
        ("Sized", "1", "Type 'int32' does not conform to protocol 'Sized'"),
        ("Sized", "Plain()", "Protocol 'Sized' requires method 'len'"),
        ("Stringable", "use[int32]", "Type 'use' does not conform to protocol 'Stringable'"),
        ("Stringable", "Wrong()", "Protocol 'Stringable' method 'to_string' has incompatible signature"),
        ("Stringable", "[Wrong()]", "Type 'list[Wrong]' does not conform to protocol 'Stringable'"),
        ("Text", "Plain()", "Protocol 'Text' requires method 'to_string'"),
    ],
)
def test_a_type_that_does_not_satisfy_a_core_bound(bound: str, argument: str, message: str) -> None:
    error = failure(
        f"""{WRONG}
protocol Text:
    fn to_string(self) -> string
class Plain:
    size: int32 = 0
fn use[T: {bound}](value: T) -> None:
    return
fn main() -> None:
    use({argument})
"""
    )
    assert (error.code, error.message, error.line) == ("E0304", message, 12)


@pytest.mark.parametrize(
    ("statement", "kind", "protocol"),
    [
        ("let text: Stringable = 1", "int32", "Stringable"),
        ("let size: Sized = 'abc'", "string", "Sized"),
        ("let texts: list[Stringable] = [[1]]", "list[int32]", "Stringable"),
        ("show(1)", "int32", "Stringable"),
        ("pass_on(1)", "int32", "Stringable"),
    ],
)
def test_a_built_in_value_is_not_a_protocol_value(statement: str, kind: str, protocol: str) -> None:
    error = failure(
        f"""
fn show(value: Stringable) -> None:
    return
fn pass_on[T: Stringable](value: T) -> None:
    show(value)
fn main() -> None:
    {statement}
"""
    )
    assert (error.code, error.line) == ("E0305", 6)
    assert error.message == f"A value of type {kind} cannot become a value of protocol '{protocol}'"
    assert error.help == f"Take the value with a type parameter: [T: {protocol}]"


def test_text_still_has_no_plus() -> None:
    error = failure("fn twice[T: Stringable](value: T) -> string:\n    return value + value\n")
    assert (error.code, error.message) == ("E0300", "Cannot perform operation '+' between T and T")


def test_provided_methods_take_no_arguments() -> None:
    check(
        "fn main() -> None:\n    let one = 1\n    one.to_string(2)\n",
        "E0306",
        (3, 9),
        "to_string expects no arguments",
        None,
        None,
    )


def test_a_class_name_has_no_to_string() -> None:
    error = failure("class Plain:\n    size: int32 = 0\nfn main() -> None:\n    Plain.to_string()\n")
    assert (error.code, error.message) == ("E0362", "Unknown member 'to_string' on 'Plain'")


def test_a_program_can_use_the_names_of_the_core_protocols() -> None:
    analyze(
        """
        protocol Sized:
            fn size(self) -> int32
        class Stringable:
            pub fn size(self) -> int32:
                return 5
        fn use[T: Sized](value: T) -> int32:
            return value.size()
        fn main() -> None:
            print(use(Stringable()))
        """
    )


def test_a_program_that_does_not_name_sized_does_not_carry_it() -> None:
    assert not [name for name in analyze("fn main() -> None:\n    print(1)\n")["symbols"] if "Sized" in name]


@pytest.mark.parametrize(
    ("line", "kind"),
    [
        ("from shapes import Stringable", "Stringable"),
        ("from shapes import Shape as Stringable", "Stringable"),
        ("from shapes import Shape as Sized", "Sized"),
        ("import shapes as Stringable", "Stringable.Shape"),
    ],
)
def test_an_import_hides_a_core_protocol(tmp_path, line: str, kind: str) -> None:
    protocols = "".join(f"export protocol {name}:\n    fn size(self) -> int32\n" for name in ("Stringable", "Shape"))
    program = f"{line}\nfn size(shape: {kind}) -> int32:\n    return shape.size()\nfn main() -> None:\n    return\n"
    analyze_modules(tmp_path, program, shapes=f"module shapes\n{protocols}")


def test_a_generic_body_cannot_perform_the_effect_of_a_text() -> None:
    source = f"""{NOISY}
class Box[T]:
    value: T
    fn new(value: T):
        self.value = value
    pub fn show(self) -> None:
        print(self.value)
        print(self.value)
    pub fn text(self) -> string:
        return `{{self.value}}`
fn main() -> None:
    Box(Noisy()).show()
"""
    note = "'Noisy.to_string' performs Log: a generic body cannot perform it"
    error = failure(source)  # One error, for all the places of the class that show the value.
    assert (error.code, error.line, error.note) == ("E0307", 19, note)


@pytest.mark.parametrize("call", ["show(value)", "Box[N](value).show()"])
def test_a_value_of_another_protocol_does_not_become_a_stringable_value(call: str) -> None:
    error = failure(
        f"""
protocol N:
    fn n(self) -> int32
class D:
    pub fn n(self) -> int32:
        return 1
fn show[T: Stringable](value: T) -> string:
    let text: Stringable = value
    return text.to_string()
class Box[T: Stringable]:
    held: T
    fn new(held: T):
        self.held = held
    pub fn show(self) -> string:
        let text: Stringable = self.held
        return text.to_string()
fn main() -> None:
    let value: N = D()
    print({call})
"""
    )
    assert (error.code, error.message) == ("E0305", "A value of type N cannot become a value of protocol 'Stringable'")


@pytest.mark.parametrize(("statement", "code"), [("print(s)", "E0307"), ("string(s)", "E0300"), ("`{s}`", "E0300")])
def test_a_protocol_whose_text_performs_an_effect_gives_no_text(statement: str, code: str) -> None:
    error = failure(
        f"""{NOISY}
protocol Loud:
    fn to_string(self) -> string & {{Log}}
fn work() -> None & {{Log}}:
    let s: Loud = Noisy()
    {statement}
"""
    )
    assert (error.code, error.note) == (code, "'Loud.to_string' performs Log: call it and show its result")


@pytest.mark.parametrize("name", ["Sized", "Stringable"])
def test_a_generic_class_alone_names_a_core_protocol(parse, name: str) -> None:
    source = f"class Holder[T: {name}]:\n    value: T\n\n    fn new(value: T):\n        self.value = value\n"
    SemanticAnalyzer(parse(source)).analyze()


HOLDERS = """
record Rec[U]:
    a: U
@derive(Comparable)
record Ordered[U]:
    a: U
enum En[U]:
    One { a: U }
    Nil
@derive(Comparable)
enum OrderedEn[U]:
    One { a: U }
    Nil
class Box[U]:
    pub a: U
    fn new(self, a: U) -> None:
        self.a = a
@derive(Equatable, Hashable, Comparable, Cloneable, Stringable)
class Full[U]:
    pub a: U
    fn new(self, a: U) -> None:
        self.a = a
enum Expr[U]:
    Num { value: int64 } -> Expr[int64]
    Many { items: list[U] } -> Expr[list[U]]
    Held { value: U }
"""
PROTOCOLS = ("Stringable", "Equatable", "Hashable", "Comparable", "Cloneable")


# The table "What each type has" of SEP-058, for a type parameter whose bound is the protocol.
@pytest.mark.parametrize(
    ("kind", "missing"),
    [
        ("T", ""),
        ("list[T]", "Hashable Comparable"),
        ("set[T]", "Hashable Comparable"),
        ("map[string, T]", "Hashable Comparable"),
        ("map[T, int32]", "Hashable Comparable"),
        ("array[T, 2]", "Comparable"),
        ("tuple[T, T]", ""),
        ("tuple[T, ...]", ""),
        ("Option[T]", "Comparable"),
        ("Result[T, string]", "Comparable"),
        ("Rec[T]", "Comparable"),
        ("Ordered[T]", ""),
        ("En[T]", "Comparable"),
        ("OrderedEn[T]", ""),
        ("Box[T]", "Comparable Cloneable"),
        ("Full[T]", ""),
        ("Expr[T]", "Hashable Comparable"),
        ("Option[list[tuple[T, Rec[T]]]]", "Hashable Comparable"),
    ],
)
def test_a_type_has_the_core_protocols_of_the_type_parameter_that_it_holds(kind: str, missing: str) -> None:
    lacks = set()
    for protocol in PROTOCOLS:
        source = (
            f"{HOLDERS}record Need[V: {protocol}]:\n    value: V\n"
            f"fn take[T: {protocol}](value: Need[{kind}]) -> None:\n    print(1)\n"
        )
        try:
            analyze(source)
        except (SemanticError, SemanticExceptionGroup) as error:
            assert {found.code for found in getattr(error, "exceptions", [error])} == {"E0304"}
            lacks.add(protocol)
    assert lacks == set(missing.split())


@pytest.mark.parametrize("kind", ["T", "list[T]", "Option[T]", "Rec[T]", "En[T]", "Expr[T]"])
@pytest.mark.parametrize("bound", ["", ": Sized"])
def test_a_type_parameter_without_a_text_gives_none_to_the_type_that_holds_it(kind: str, bound: str) -> None:
    error = failure(
        f"{HOLDERS}record Need[V: Stringable]:\n    value: V\n"
        f"fn take[T{bound}](value: Need[{kind}]) -> None:\n    print(1)\n"
    )
    assert error.code == "E0304"
    assert "conform to protocol 'Stringable'" in error.message


def test_a_class_with_a_text_says_nothing_of_its_type_arguments() -> None:
    error = failure("""
class Box[U]:
    pub n: int32 = 0
enum Expr[U]:
    Inner { value: U } -> Expr[Box[U]]
    Nil
record Need[V: Stringable]:
    value: V
fn take[T: Stringable](value: Need[Expr[T]]) -> None:
    print(1)
""")
    assert (error.code, error.message) == ("E0304", "Type 'Expr[T]' does not conform to protocol 'Stringable'")


@pytest.mark.parametrize("value", ["name", "keeper.kept", "None"])
def test_a_place_of_type_none_has_a_text(value: str) -> None:
    analyze(f"""
class Keeper:
    pub kept: None = None
fn show[T](value: T) -> None:
    print(`{{value}}`)
fn main() -> None:
    let keeper = Keeper()
    let name: None = None
    print({value})
    print(`{{{value}}}`)
    string({value})
    show({value})
""")
