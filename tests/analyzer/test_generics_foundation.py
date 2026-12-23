from textwrap import dedent

import pytest

from conftest import find_all
from src.analyzer import SemanticAnalyzer
from src.analyzer.schema import TypeMismatchError
from src.analyzer.types import INT32, STRING, GenericType
from src.lexer import Lexer
from src.parser import ASTType, Parser


def analyze(source: str):
    tokens = Lexer("generics-foundation.sl", dedent(source).splitlines()).tokenize()
    return SemanticAnalyzer(Parser(tokens).parse()).analyze()


def rejects(source: str, text: str) -> None:
    with pytest.raises(Exception) as error:
        analyze(source)
    assert text in str(error.value)


def test_generic_function_binds_type_parameters_in_signature_and_body() -> None:
    result = analyze("""
        fn identity[T](value: T) -> T:
            return value
    """)

    function = result["symbols"]["identity"]
    assert function.type_parameters == ("T",)
    assert str(function.type.parameters[0]) == "T"
    assert function.type.returns == function.type.parameters[0]


def test_generic_class_binds_type_parameters_in_attributes() -> None:
    result = analyze("""
        class Box[T]:
            value: T
    """)

    class_symbol = result["symbols"]["Box"]
    assert class_symbol.type_parameters == ("T",)
    assert str(class_symbol.attributes["value"].type) == "T"


def test_user_defined_generic_annotation_resolves_arguments() -> None:
    result = analyze("""
        class Box[T]:
            value: T

        fn use(box: Box[int32]) -> None:
            return
    """)

    parameter_type = result["symbols"]["use"].type.parameters[0]
    assert str(parameter_type) == "Box[int32]"
    assert parameter_type.arguments[0].name == "int32"


def test_unknown_generic_name_is_rejected() -> None:
    rejects("let value: Missing[int32] = None", "Unknown generic type 'Missing'")


def test_duplicate_generic_parameters_are_rejected() -> None:
    rejects("fn identity[T, T](value: T) -> T:\n    return value", "Duplicate type parameter 'T'")


def test_generic_application_arity_is_validated() -> None:
    rejects(
        "class Box[T]:\n    value: T\n\nfn use(box: Box[int32, string]) -> None:\n    return",
        "Generic type 'Box' expects 1 argument(s), got 2",
    )


def test_type_parameters_must_be_bound() -> None:
    rejects("fn bad(value: T) -> None:\n    return", "Unknown type 'T'")


def test_generic_class_call_specializes_constructor_and_result() -> None:
    result = analyze("""
        class Box[T]:
            value: T

            fn new(value: T):
                self.value = value

        fn main() -> None:
            let box: Box[int32] = Box[int32](42)
    """)

    call = result["body"][1].children[0].children[0]
    assert call.metadata["resolved_type_arguments"] == (INT32,)
    assert call.metadata["specialized_signature"].parameters == (INT32,)
    assert result["node_types"][id(call)] == GenericType(result["symbols"]["Box"].type, (INT32,))


def test_generic_class_member_access_substitutes_attribute_type() -> None:
    result = analyze("""
        class Box[T]:
            value: T

            fn new(value: T):
                self.value = value

        fn main() -> None:
            let box: Box[int32] = Box[int32](42)
            let value: int32 = box.value
    """)

    assert result["diagnostics"] == []


def test_generic_class_call_can_infer_type_from_constructor_argument() -> None:
    result = analyze("""
        class Box[T]:
            value: T

            fn new(value: T):
                self.value = value

        fn main() -> None:
            let box = Box(42)
    """)

    call = result["body"][1].children[0].children[0]
    assert call.metadata["resolved_type_arguments"] == (INT32,)


def test_generic_class_call_rejects_wrong_type_argument_arity() -> None:
    rejects(
        """
        class Box[T]:
            value: T

            fn new(value: T):
                self.value = value

        fn main() -> None:
            let box = Box[int32, string](42)
    """,
        "Class 'Box' expects 1 type argument(s), got 2",
    )


def test_generic_class_call_checks_explicit_constructor_type() -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze("""
            class Box[T]:
                value: T

                fn new(value: T):
                    self.value = value

            fn main() -> None:
                let box = Box[string](42)
        """)

    assert any(isinstance(item, TypeMismatchError) for item in error.value.exceptions)


def test_generic_class_call_requires_explicit_or_inferable_type_arguments() -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze("""
            class Box[T]:
                value: int32 = 0

                fn new():
                    return self

            fn main() -> None:
                let box = Box()
        """)

    assert any("Could not infer type parameter" in str(item) for item in error.value.exceptions)


def test_generic_instance_method_infers_its_own_type_parameter() -> None:
    result = analyze(
        """
        class Box[T]:
            value: T

            fn new(value: T):
                self.value = value

            fn convert[U](value: U) -> U:
                return value

        fn main() -> None:
            let box: Box[int32] = Box[int32](1)
            let value: string = box.convert('x')
        """
    )

    member_call = result["body"][1].children[1].children[0].children[0]
    assert member_call.metadata["resolved_type_arguments"] == (STRING,)


def test_generic_class_call_infers_from_expected_result_type() -> None:
    result = analyze(
        """
        class Box[T]:
            value: int32 = 0

            fn new():
                return self

        fn make() -> Box[string]:
            return Box()
        """
    )

    call = result["body"][1].children[0].children[0]
    assert call.metadata["resolved_type_arguments"] == (STRING,)


def test_generic_inference_preserves_omitted_default_parameters() -> None:
    result = analyze("""
        fn choose[T](first: int32 = 1, second: T) -> T:
            return second

        fn main() -> None:
            let value: string = choose(second='x')
    """)

    call = result["body"][1].children[0].children[0]
    assert call.metadata["resolved_type_arguments"] == (STRING,)


def test_bounded_generic_method_preserves_and_enforces_bound() -> None:
    rejects(
        """
        protocol Sized:
            length: int32

        class Box:
            length: int32 = 1

            fn convert[T: Sized](value: T) -> T:
                return value

        class Empty:
            value: int32 = 0

        fn main() -> None:
            let box = Box()
            box.convert[Empty](Empty())
        """,
        "Protocol 'Sized' requires field 'length'",
    )


def test_bounded_class_method_body_uses_class_protocol_bound() -> None:
    result = analyze(
        """
        protocol Sized:
            length: int32

        class Holder[T: Sized]:
            fn read(self, value: T) -> int32:
                return value.length
        """
    )

    assert result["diagnostics"] == []
    assert result["symbols"]["Holder"].methods["read"].type_parameter_bounds == ()


def test_bounded_method_symbol_preserves_bound_metadata() -> None:
    result = analyze(
        """
        protocol Sized:
            length: int32

        class Box:
            fn convert[T: Sized](value: T) -> T:
                return value
        """
    )

    assert result["symbols"]["Box"].methods["convert"].type_parameter_bounds == ("Sized",)


def test_generic_method_substitution_composes_transitive_inheritance() -> None:
    result = analyze("""
        class Base[T]:
            value: T

            fn new(value: T):
                self.value = value

            fn get(self) -> T:
                return self.value

        class Mid[U](Base[U]):
            marker: int32 = 0

        class Child[V](Mid[V]):
            marker2: int32 = 0

        fn main() -> None:
            let child: Child[int32] = Child[int32](7)
            let value: int32 = child.get()
    """)

    assert result["diagnostics"] == []


@pytest.mark.parametrize(
    ("statement", "message"),
    [
        ("let wide: Box[int64] = narrow", "Cannot assign Box[int32] to Box[int64]"),
        ("let wide: list[Box[int64]] = [narrow]", "Cannot assign list[Box[int32]] to list[Box[int64]]"),
        ("let wide: Option[Box[int64]] = narrow", "Cannot assign Box[int32] to Option[Box[int64]]"),
        ("let shown: int64 = show(narrow)", "Argument 1 expects Box[int64], got Box[int32]"),
        ("let base: Box[Animal] = Box[Dog](Dog())", "Cannot assign Box[Dog] to Box[Animal]"),
    ],
)
def test_generic_class_specializations_are_invariant(statement: str, message: str) -> None:
    # docs/examples/03-advanced/20-generics.sl
    rejects(
        f"""
        class Box[T]:
            pub value: T

            fn new(value: T):
                self.value = value

        class Animal:
            pub legs: int32 = 4

        class Dog(Animal):
            pub age: int32 = 1

        fn show(box: Box[int64]) -> int64:
            return box.value

        fn main() -> None:
            let narrow = Box[int32](3)
            {statement}
        """,
        message,
    )


GENERIC_CALLBACKS = """
    fn apply[T](x: T, f: Callable[T, int64]) -> int64:
        return f(x)

    fn apply_first[T](f: Callable[T, int64], x: T) -> int64:
        return f(x)

    fn twice[T](x: T, f: Callable[T, T]) -> T:
        return f(f(x))
"""


@pytest.mark.parametrize(
    ("call", "bound"),
    [
        ("apply('ab', lambda s: string -> int64 => len(s))", STRING),
        ("twice(2, lambda v: int32 -> int32 => v + 1)", INT32),
        ("apply('ab', lambda s => len(s))", STRING),
        ("apply_first(lambda s => len(s), 'ab')", STRING),
        ("twice(3, lambda v => v * 2)", INT32),
    ],
)
def test_generic_call_infers_type_parameter_with_inline_lambda(call: str, bound) -> None:
    # docs/examples/03-advanced/20-generics.sl
    result = analyze(f"{GENERIC_CALLBACKS}\n    fn main() -> None:\n        print({call})\n")

    assert result["diagnostics"] == []
    call_node = next(node for node in find_all(result["body"][-1], ASTType.CALL_EXPRESSION) if node.value != "print")
    assert call_node.metadata["resolved_type_arguments"] == (bound,)


def test_generic_call_rejects_lambda_annotation_that_conflicts_with_argument() -> None:
    # docs/examples/03-advanced/20-generics.sl
    rejects(
        f"{GENERIC_CALLBACKS}\n    fn main() -> None:\n        print(apply(1, lambda s: string -> int64 => len(s)))\n",
        "Conflicting inference for type parameter 'T': int32 and string",
    )


_COUNTER = """
class Counter[T]:
    pub count: int32 = 0

class Pair[A, B]:
    pub a: A
    pub b: B

    fn new(a: A, b: B):
        self.a = a
        self.b = b
"""


@pytest.mark.parametrize(
    "body",
    [
        # A method of a generic class.
        "class Box[T]:\n    pub v: T\n\n    fn new(v: T):\n        self.v = v\n\n"
        "    fn counter(self) -> int32:\n        return Counter[T]().count\n",
        # A generic method.
        "class Box[T]:\n    pub v: T\n\n    fn new(v: T):\n        self.v = v\n\n"
        "    fn pair[U](self, u: U) -> Pair[U, T]:\n        return Pair[U, T](u, self.v)\n",
        # A local function of a generic function and of a method.
        "fn outer[T](x: T) -> int32:\n    fn inner() -> int32:\n        return Counter[T]().count\n"
        "    return inner()\n",
        "class Box[T]:\n    fn count(self) -> int32:\n        fn inner() -> int32:\n"
        "            return Counter[T]().count\n        return inner()\n",
    ],
)
def test_a_specialized_body_builds_classes_of_its_type_parameters(body: str) -> None:
    # docs/examples/03-advanced/20-generics.sl: `Outer[T]` builds an `Inner[T]`, in methods too.
    analyze(_COUNTER + body)


def test_a_local_generic_function_builds_classes_of_its_type_parameters() -> None:
    # docs/examples/03-advanced/20-generics.sl: a local function is specialized like a top-level one.
    analyze(
        _COUNTER
        + "fn main() -> None:\n    fn loc[T](x: T) -> int32:\n        return Counter[T]().count\n"
        + "    print(loc[int32](1))\n"
    )


def test_a_hidden_type_parameter_is_another_type() -> None:
    # docs/examples/01-basics/07c-local-functions-captures-and-generics.sl
    rejects(
        """fn outer[T](value: T) -> None:
    fn inner[T](v: T) -> T:
        return value
    print(inner(1))
""",
        "Cannot return T from function returning T'",
    )


def test_arguments_decide_type_parameters_before_the_expected_type() -> None:
    # docs/examples/03-advanced/20-generics.sl: a generic result converts like any other value.
    analyze(
        """
        protocol Shape:
            fn sides(self) -> int32:
                ...

        class Square:
            pub fn sides(self) -> int32:
                return 4

        fn same[T](value: T) -> T:
            return value

        fn listed[T](values: list[T]) -> list[T]:
            return values

        fn read(value: Option[int32]) -> int32:
            return value ?? 0

        fn main() -> None:
            let number: Option[int32] = same(3)
            let shape: Shape = same(Square())
            let empty: list[int32] = listed([])
            print(read(same(3)))
        """
    )


def test_a_value_with_an_error_does_not_report_its_protocol_too() -> None:
    with pytest.raises(ExceptionGroup) as raised:
        analyze(
            """
            protocol Shape:
                sides: int32

            fn read(value: Shape) -> int32:
                return value.sides

            fn main() -> None:
                print(read(missing))
            """
        )
    assert [error.message for error in raised.value.exceptions] == ["Undefined variable 'missing'"]


_STATIC_BOX = """
class Item:
    pub n: int32 = 7

class Box[T]:
    pub value: T

    fn new(value: T):
        self.value = value

    pub static fn make(value: T) -> Box[T]:
        return Box[T](value)

    pub static fn read() -> string:
        return input()

"""


@pytest.mark.parametrize(
    ("expression", "code", "message"),
    [
        ("Box.make(3)", "E0372", "Class 'Box' expects 1 type argument(s), got 0"),
        ("Box[int32, string].make(3)", "E0372", "Class 'Box' expects 1 type argument(s), got 2"),
        ("Box[Nope].make(3)", "E0361", "Unknown type argument 'Nope'"),
        ("Box[count].make(3)", "E0372", "Generic type argument must name a type, not a value"),
        ("Item[int32].make()", "E0372", "Class 'Item' is not generic"),
        ("count[int32].make()", "E0372", "Type arguments require a class, but 'count' is not one"),
        ("Box[int32].make('x')", "E0307", "Argument 1 expects int32, got string"),
        ("Box[Item].nope(1)", "E0362", "Unknown member 'nope' on 'Box'"),
        ("ptr[int32].null()", "E0362", "ptr[T] has no static members"),
        ("ptr[Item].null()", "E0362", "ptr[T] has no static members"),
    ],
)
def test_static_call_checks_the_type_arguments_of_its_class(expression: str, code: str, message: str) -> None:
    # docs/examples/03-advanced/20-generics.sl: `Box[int32].of(2)` calls a static method of one specialization.
    with pytest.raises(ExceptionGroup) as error:
        analyze(f"{_STATIC_BOX}fn main() -> None:\n    let count = 3\n    let made = {expression}\n")

    first = error.value.exceptions[0]
    assert (first.code, first.message) == (code, message)


@pytest.mark.parametrize("argument", ["int32", "Item", "Box[Item]"])
def test_static_call_returns_its_specialization(argument: str) -> None:
    result = analyze(f"{_STATIC_BOX}fn build(value: {argument}) -> None:\n    let made = Box[{argument}].make(value)\n")

    declaration = result["body"][-1].children[0]
    assert str(result["node_types"][id(declaration.children[0])]) == f"Box[{argument}]"


def test_static_method_of_another_generic_class_takes_the_type_parameters() -> None:
    analyze(f"{_STATIC_BOX}class Other[T]:\n    fn use(value: T) -> None:\n        let made = Box[T].make(value)\n")


@pytest.mark.parametrize("argument", ["int32", "Item"])
def test_blocking_static_method_is_found_before_its_caller_is_checked(argument: str) -> None:
    rejects(
        f"{_STATIC_BOX}async fn first() -> None:\n    print(second())\n\n"
        f"fn second() -> string:\n    return Box[{argument}].read()\n",
        "Blocking call in async fn would stop every Task",
    )


@pytest.mark.parametrize(
    ("expression", "help_text"),
    [("Box.make(3)", "Write `Box[T].make`, with a type in place of T"), ("Box.value", None)],
)
def test_missing_type_arguments_suggest_only_a_static_call(expression: str, help_text: str | None) -> None:
    # docs/examples/03-advanced/20-generics.sl: only a static method can be reached through a specialization.
    with pytest.raises(ExceptionGroup) as error:
        analyze(f"{_STATIC_BOX}fn main() -> None:\n    print({expression})\n")

    first = error.value.exceptions[0]
    assert (first.code, first.help) == ("E0372", help_text)


def test_self_names_the_specialized_class() -> None:
    # docs/examples/03-advanced/20-generics.sl: `Self` in `Box[T]` is `Box[T]`, as an argument and a result.
    result = analyze(
        """
        class Box[T]:
            pub value: T

            fn new(value: T):
                self.value = value

            pub fn pick(self, other: Self, first: bool) -> Self:
                return first ? self : other

        fn main() -> None:
            let box = Box[int32](1).pick(Box[int32](2), true)
        """
    )

    declaration = result["body"][-1].children[0]
    assert str(result["node_types"][id(declaration.children[0])]) == "Box[int32]"


def test_inherited_field_takes_the_arguments_of_every_generic_base() -> None:
    # docs/examples/03-advanced/20-generics.sl: `value` is a `B` of `Box`, two classes up.
    result = analyze(
        """
        class Box[B]:
            pub value: B

            fn new(value: B):
                self.value = value

        class Middle[A, B](Box[A]):
            fn new(value: A):
                super(value)

        class Low[A, B](Middle[tuple[B, A], A]):
            fn new(value: tuple[B, A]):
                super(value)

        fn main() -> None:
            let value = Low[int32, string](('x', 1)).value
        """
    )

    declaration = result["body"][-1].children[0]
    assert str(result["node_types"][id(declaration.children[0])]) == "tuple[string, int32]"


@pytest.mark.parametrize("call", ["count([1])", "Bag[list[int32]]({}).items.len()"])
def test_type_argument_of_a_map_key_must_be_hashable(call: str) -> None:
    # docs/examples/03-advanced/20-generics.sl
    with pytest.raises((ExceptionGroup, TypeMismatchError)) as error:
        analyze(f"""
        class Bag[K]:
            pub items: map[K, int32]

            fn new(items: map[K, int32]):
                self.items = items

        fn count[K](key: K) -> int64:
            let items: map[K, int32] = {{key: 1}}
            return items.len()

        fn main() -> None:
            print({call})
        """)
    errors = getattr(error.value, "exceptions", (error.value,))
    assert any("Map key type 'list[int32]' is not hashable" in str(item) for item in errors)
