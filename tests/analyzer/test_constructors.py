from textwrap import dedent

import pytest

from src.analyzer import SemanticAnalyzer
from src.lexer import Lexer
from src.parser import Parser


def analyze(source: str):
    tokens = Lexer("constructors.sl", dedent(source).splitlines()).tokenize()
    return SemanticAnalyzer(Parser(tokens).parse()).analyze()


def test_class_new_signature_validates_constructor_call() -> None:
    result = analyze(
        """
        class Counter:
            value: int32 = 0

            fn new(value: int32) -> Counter:
                self.value := value
                return self

        fn main() -> None:
            let counter: Counter = Counter(10)
        """
    )

    assert result["body"]


def test_constructor_call_accepts_named_arguments_out_of_order() -> None:
    result = analyze(
        """
        class Counter:
            value: int32
            label: string

            fn new(value: int32, label: string):
                self.value = value
                self.label = label

        fn main() -> None:
            let counter: Counter = Counter(label='x', value=42)
        """
    )

    assert result["body"]


def test_call_rejects_positional_argument_after_named_argument() -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze(
            """
            fn add(left: int32, right: int32):
                return left + right

            fn main() -> None:
                add(left=1, 2)
            """
        )

    assert any("Positional argument cannot follow named argument" in str(item) for item in error.value.exceptions)


@pytest.mark.parametrize(
    ("call", "message"),
    [
        ("add(left=1, left=2)", "Argument 'left' was provided more than once"),
        ("add(middle=1, right=2)", "Unknown argument 'middle'"),
        ("add(right=2)", "Missing required argument 'left'"),
    ],
)
def test_named_argument_errors_are_reported(call: str, message: str) -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze(
            f"""
            fn add(left: int32, right: int32):
                return left + right

            fn main() -> None:
                {call}
            """
        )

    assert any(message in str(item) for item in error.value.exceptions)


def test_call_uses_parameter_default_when_argument_is_omitted() -> None:
    result = analyze(
        """
        fn add(left: int32, right: int32 = 1) -> int32:
            return left + right

        fn main() -> int32:
            return add(41)
        """
    )

    assert result["body"]


def test_default_can_reference_previous_parameter() -> None:
    result = analyze(
        """
        fn add(left: int32, right: int32 = left + 1) -> int32:
            return right
        """
    )

    assert result["body"]


def test_instance_constructor_call_is_rejected() -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze(
            """
            class Counter:
                value: int32

                fn new(value: int32):
                    self.value = value

            fn main() -> None:
                let counter: Counter = Counter(1)
                counter.new(2)
            """
        )

    assert any("constructor" in str(item).lower() for item in error.value.exceptions)


def test_derived_constructor_allows_parent_without_new() -> None:
    result = analyze(
        """
        class Parent:
            value: int32 = 41

        class Child(Parent):
            own: int32

            fn new(own: int32):
                self.own = own
        """
    )

    assert result["body"]


def test_multiple_inheritance_super_pool_accepts_named_base_arguments() -> None:
    result = analyze(
        """
        class A:
            a: int32

            fn new(a: int32):
                self.a = a

        class B:
            b: int32

            fn new(b: int32):
                self.b = b

        class C(A, B):
            c: int32

            fn new(a: int32, b: int32, c: int32):
                super(a=a, b=b)
                self.c = c
        """
    )

    assert result["body"]


@pytest.mark.parametrize(
    ("source", "message"),
    [
        ("Counter()", "expects 1 arguments, got 0"),
        ("Counter('wrong')", "expects int32, got string"),
    ],
)
def test_class_new_signature_rejects_invalid_calls(source: str, message: str) -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze(
            f"""
            class Counter:
                fn new(value: int32) -> Counter:
                    return self

            fn main() -> None:
                let counter: Counter = {source}
            """
        )

    assert any(message in str(item) for item in error.value.exceptions)


def test_class_without_new_has_zero_argument_constructor() -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze(
            """
            class Empty:
                value: int32 = 0

            fn main() -> None:
                let value: Empty = Empty(1)
            """
        )

    assert any("expects 0 arguments, got 1" in str(item) for item in error.value.exceptions)


def test_class_without_new_rejects_construction_with_required_fields() -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze(
            """
            class Required:
                value: int32

            fn main() -> None:
                let value: Required = Required()
            """
        )

    assert any("required" in str(item).lower() for item in error.value.exceptions)


def test_constructor_without_return_annotation_returns_self_implicitly() -> None:
    result = analyze(
        """
        class Counter:
            value: int32

            fn new(value: int32):
                self.value = value

        fn main():
            let counter: Counter = Counter(42)
        """
    )

    constructor = result["symbols"]["Counter"].methods["new"]
    assert str(constructor.type.returns) == "Counter"


def test_constructor_self_return_annotation_resolves_to_class() -> None:
    result = analyze(
        """
        class Counter:
            value: int32

            fn new(value: int32) -> Self:
                self.value = value
                return self
        """
    )

    assert str(result["symbols"]["Counter"].methods["new"].type.returns) == "Counter"


def test_main_without_return_annotation_defaults_to_int32() -> None:
    result = analyze(
        """
        fn main():
            let value: int32 = 1
        """
    )

    assert str(result["symbols"]["main"].type.returns) == "int32"


def test_main_none_annotation_rejects_integer_return() -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze(
            """
            fn main() -> None:
                return 42
            """
        )

    assert any("Cannot return int32" in str(item) for item in error.value.exceptions)


def test_main_none_annotation_accepts_none_return() -> None:
    result = analyze(
        """
        fn main() -> None:
            return None
        """
    )

    assert str(result["symbols"]["main"].type.returns) == "int32"


@pytest.mark.parametrize("annotation", ["string", "bool", "int64"])
def test_main_rejects_return_annotation_other_than_none_or_int32(annotation: str) -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze(
            f"""
            fn main() -> {annotation}:
                return None
            """
        )

    assert any("main" in str(item).lower() and "return" in str(item).lower() for item in error.value.exceptions)


def test_constructor_rejects_return_type_other_than_current_class() -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze(
            """
            class Counter:
                value: int32

                fn new(value: int32) -> int32:
                    return value
            """
        )

    assert any("Constructor 'new' must return its class type" in str(item) for item in error.value.exceptions)


def test_option_field_initializer_requires_inner_type() -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze(
            """
            class Counter:
                value: Option[string] = 42

                fn new(value: Option[string]):
                    return self
            """
        )

    assert any("Cannot assign" in str(item) for item in error.value.exceptions)


def test_option_field_initializer_accepts_inner_type() -> None:
    result = analyze(
        """
        class Counter:
            value: Option[string] = 'ready'

            fn new(value: Option[string]):
                return self
        """
    )

    assert result["body"]


def test_derived_constructor_accepts_explicit_super_call() -> None:
    result = analyze(
        """
        class Person:
            name: string = 'Unknown'

            fn new(name: string):
                self.name := name

        class Employee(Person):
            department: string

            fn new(department: string):
                super('R&D')
                self.department = department
        """
    )

    assert result["body"]


def test_derived_constructor_implicitly_calls_parent_with_defaults() -> None:
    result = analyze(
        """
        class Person:
            name: string = 'Unknown'

            fn new(name: string):
                self.name := name

        class Employee(Person):
            department: string

            fn new(department: string):
                self.department = department
        """
    )

    assert result["body"]


def test_derived_constructor_without_super_rejects_required_parent_fields() -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze(
            """
            class Person:
                age: int32

                fn new(age: int32):
                    self.age = age

            class Employee(Person):
                department: string

                fn new(department: string):
                    self.department = department
            """
        )

    assert any("super" in str(item).lower() for item in error.value.exceptions)


def test_derived_constructor_without_super_checks_required_ancestor_constructor() -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze(
            """
            class Root:
                fn new(seed: int32):
                    return self

            class Middle(Root):
                marker: int32 = 0

            class Leaf(Middle):
                label: string

                fn new(label: string):
                    self.label = label
            """
        )

    assert any("super" in str(item).lower() for item in error.value.exceptions)


def test_multiple_inheritance_super_allows_omitted_default_arguments() -> None:
    result = analyze(
        """
        class A:
            a: int32 = 0

            fn new(a: int32 = 0):
                self.a := a

        class B:
            b: int32

            fn new(b: int32):
                self.b = b

        class C(A, B):
            c: int32

            fn new(b: int32, c: int32):
                super(b=b)
                self.c = c
        """
    )

    assert result["body"]


def test_multiple_inheritance_super_requires_second_base_arguments() -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze(
            """
            class A:
                fn new(value: int32):
                    self.value = value

            class B:
                required: int32

                fn new(required: int32):
                    self.required = required

            class C(A, B):
                fn new(value: int32):
                    super(value=value)
            """
        )

    assert any("required super argument 'required'" in str(item) for item in error.value.exceptions)


def test_multiple_inheritance_super_validates_required_grandparent() -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze(
            """
            class Root:
                fn new(seed: int32):
                    return self

            class A(Root):
                fn new():
                    super()

            class B:
                fn new():
                    return self

            class C(A, B):
                fn new():
                    super()
            """
        )

    assert any("super" in str(item).lower() for item in error.value.exceptions)


def test_static_constructor_is_rejected() -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze(
            """
            class Counter:
                value: int32

                static fn new(value: int32):
                    return self
            """
        )

    assert any("static" in str(item).lower() for item in error.value.exceptions)


def test_constructor_rejects_required_field_left_uninitialized() -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze(
            """
            class Counter:
                value: int32

                fn new(value: int32):
                    return self
            """
        )

    assert any("initialize" in str(item).lower() for item in error.value.exceptions)


@pytest.mark.parametrize(
    "expression",
    [
        "present ?? (self.value = value)",
        "receiver?.accept(self.value = value)",
    ],
)
def test_constructor_rejects_field_initialized_only_in_optional_branch(expression: str) -> None:
    # docs/examples/02-intermediate/18-destructuring.sl: optional branches may be skipped.
    with pytest.raises(ExceptionGroup) as error:
        analyze(
            f"""
            class Receiver:
                fn accept(self, value: int32) -> int32:
                    return value
            class Counter:
                value: int32
                fn new(value: int32, present: Option[int32], receiver: Option[Receiver]):
                    let ignored = {expression}
            """
        )
    assert any("initialize" in str(item).lower() for item in error.value.exceptions)


def test_constructor_rejects_field_read_before_assignment() -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze(
            """
            class Counter:
                value: int32

                fn new(value: int32):
                    let copy: int32 = self.value
                    self.value = value
            """
        )

    assert any("read before" in str(item).lower() for item in error.value.exceptions)


def test_constructor_accepts_defaulted_field_without_explicit_assignment() -> None:
    result = analyze(
        """
        class Counter:
            value: int32 = 0

            fn new(value: int32):
                return self
        """
    )

    assert result["symbols"]["Counter"].attributes["value"].is_initialized


def test_class_rejects_redeclared_inherited_field() -> None:
    """Reject inherited fields whose redeclaration changes their type."""
    with pytest.raises(ExceptionGroup) as error:
        analyze(
            """
            class Parent:
                value: int32

            class Child(Parent):
                value: string
            """
        )

    assert any("inherited field type" in str(item).lower() for item in error.value.exceptions)


@pytest.mark.parametrize(
    ("source", "message"),
    [
        (
            """
            fn value(number: int32 = number) -> int32:
                return number
            """,
            "Undefined variable 'number'",
        ),
        (
            """
            fn value(number: int32 = 'wrong') -> int32:
                return number
            """,
            "Default for parameter 'number'",
        ),
    ],
)
def test_invalid_parameter_defaults_are_rejected(source: str, message: str) -> None:
    """Reject parameter defaults with invalid scope or type."""
    with pytest.raises(ExceptionGroup) as error:
        analyze(source)

    assert message in str(error.value)


def test_defaulted_field_requires_reassignment_operator() -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze(
            """
            class Counter:
                value: int32 = 0

                fn new(value: int32):
                    self.value = value
            """
        )

    assert any("initialized member" in str(item) for item in error.value.exceptions)


def test_uninitialized_field_accepts_first_assignment_operator() -> None:
    result = analyze(
        """
        class Counter:
            value: int32

            fn new(value: int32):
                self.value = value
        """
    )

    assert result["body"]


def test_option_field_without_default_may_remain_none() -> None:
    result = analyze(
        """
        class Counter:
            value: Option[int32]

            fn new(value: int32):
                return self
        """
    )

    assert result["body"]


def test_option_field_with_default_may_remain_initialized() -> None:
    result = analyze(
        """
        class Counter:
            value: Option[int32] = 0

            fn new(value: int32):
                return self
        """
    )

    assert result["body"]


def test_initialized_local_requires_reassignment_operator() -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze(
            """
            fn main() -> None:
                let value: int32 = 0
                value = 1
            """
        )

    assert any("initialized variable" in str(item) for item in error.value.exceptions)


def test_initialized_local_accepts_reassignment_operator() -> None:
    result = analyze(
        """
        fn main() -> None:
            let value: int32
            value := 1
        """
    )

    assert result["body"]


def test_constructor_does_not_require_parameter_for_initialized_field() -> None:
    result = analyze(
        """
        class Counter:
            value: int32 = 0

            fn new():
                return self
        """
    )

    assert result["symbols"]["Counter"].methods["new"]


@pytest.mark.parametrize("initialized", [False, True])
@pytest.mark.parametrize("pattern", ["let Box { value: before } = self", "let (Box { value: before },) = (self,)"])
def test_constructor_class_pattern_requires_initialized_field(initialized: bool, pattern: str) -> None:
    # docs/examples/02-intermediate/18-destructuring.sl: class fields must already be initialized.
    assignment = "self.value = value" if initialized else ""
    source = f"""class Box:
    pub value: int32
    fn new(value: int32):
        {assignment if initialized else pattern}
        {pattern if initialized else "self.value = value"}
"""
    if initialized:
        analyze(source)
    else:
        with pytest.raises(ExceptionGroup) as error:
            analyze(source)
        assert any("read before constructor initialization" in str(item) for item in error.value.exceptions)


@pytest.mark.parametrize("receiver", ["alias", "(true ? self : self)"])
def test_constructor_class_pattern_rejects_indirect_uninitialized_receiver(receiver: str) -> None:
    source = f"""class Box:
    pub value: int32
    fn new(value: int32):
        const alias = self
        let Box {{ value: before }} = {receiver}
        self.value = value
"""
    with pytest.raises(ExceptionGroup) as error:
        analyze(source)
    assert any("read before constructor initialization" in str(item) for item in error.value.exceptions)


@pytest.mark.parametrize(
    ("setup", "receiver"),
    [
        ("let receiver = self\n        receiver := other", "receiver"),
        ("let receiver = self\n        receiver := other\n        print(value)", "receiver"),
        ("let receiver = self\n        receiver := other\n        const initial = value", "receiver"),
        ("const receiver = other", "(true ? receiver : self)"),
    ],
)
def test_constructor_class_pattern_accepts_other_receiver(setup: str, receiver: str) -> None:
    analyze(f"""class Box:
    pub value: int32
    fn new(value: int32, other: Box):
        {setup}
        let Box {{ value: before }} = {receiver}
        self.value = value
""")


def test_constructor_class_pattern_rejects_reassigned_self_receiver() -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze("""class Box:
    pub value: int32
    fn new(value: int32, other: Box):
        let receiver = other
        receiver := self
        let Box { value: before } = receiver
        self.value = value
""")
    assert any("read before constructor initialization" in str(item) for item in error.value.exceptions)


@pytest.mark.parametrize(
    "rest",
    [
        "fn main() -> None:\n    print(1)\n",
        "fn new() -> int32:\n    return 1\n\nfn main() -> None:\n    print(new())\n",
        "fn helper[T](value: T) -> T:\n    return value\n\nfn main() -> None:\n    print(helper(1))\n",
    ],
)
def test_constructor_header_error_does_not_leak_into_later_declarations(rest: str) -> None:
    # docs/examples/02-intermediate/16-implicit-self-and-positional-super.sl
    source = (
        "class Base:\n    v: int32\n    fn new(v: int32):\n        self.v = v\n\n"
        "class Derived(Base):\n    fn new(v: int32):\n        print(v)\n\n" + rest
    )

    with pytest.raises(ExceptionGroup) as error:
        analyze(source)

    assert [str(item) for item in error.value.exceptions] == [
        "SemanticError: Constructor must call super(...) for required parent field 'v' at line 7, column 5"
    ]


def test_class_error_does_not_leave_self_in_scope() -> None:
    # docs/examples/02-intermediate/16-implicit-self-and-positional-super.sl
    source = (
        "class Base:\n    v: int32\n    fn new(v: int32):\n        self.v = v\n\n"
        "class Derived(Base):\n    fn new(v: int32):\n        print(v)\n\n"
        "fn main() -> None:\n    print(self)\n"
    )

    with pytest.raises(ExceptionGroup) as error:
        analyze(source)

    assert [item.message for item in error.value.exceptions] == [
        "Constructor must call super(...) for required parent field 'v'",
        "Undefined variable 'self'",
    ]


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("list[int32] = []", "[first]"),
        ("list[int32] = [1]", "[first]"),
        ("map[string, int32] = {}", "{'x': first}"),
        ("Option[int32] = None", "first"),
    ],
)
def test_constructor_changes_a_field_that_has_an_initializer(field: str, value: str) -> None:
    # docs/examples/02-intermediate/16-implicit-self-and-positional-super.sl
    source = f"class Bag:\n    items: {field}\n\n    fn new(first: int32):\n        self.items OPERATOR {value}\n"

    assert analyze(source.replace("OPERATOR", ":="))["diagnostics"] == []
    with pytest.raises(ExceptionGroup) as error:
        analyze(source.replace("OPERATOR", "="))
    assert [item.message for item in error.value.exceptions] == [
        "Cannot initialize an initialized member with '='",
    ]


@pytest.mark.parametrize("before", ["", "@derive(Comparable, Cloneable)\n"])
@pytest.mark.parametrize(
    ("constructor", "message"),
    [
        ("fn new():", "Constructor 'new' requires parameter 'n'"),
        ("fn new(n: string = 'a'):", "Constructor parameter 'n' expects int32, got string"),
    ],
)
def test_a_constructor_error_does_not_hide_the_other_methods(before: str, constructor: str, message: str) -> None:
    # Coverage: docs/examples/02-intermediate/15-constructors-and-c3.sl
    methods = "" if before else "    pub fn compare(self, other: K) -> int32:\n        return 0\n"
    source = (
        f"{before}class K:\n    pub n: int32\n    {constructor}\n        self.n = 1\n{methods}"
        "    pub fn size() -> int32:\n        return self.n\n"
        "fn main() -> None:\n    print(K() < K())\n    print(K().size())\n"
    )
    with pytest.raises(ExceptionGroup) as caught:
        analyze(source)
    assert [error.message for error in caught.value.exceptions] == [message]


@pytest.mark.parametrize("value", ["Counter(2)", "other", "None", "5", "Counter.zero()", "self.value"])
def test_constructor_rejects_a_returned_value(value: str) -> None:
    # docs/examples/02-intermediate/11-classes.sl: a constructor returns the new object.
    with pytest.raises(ExceptionGroup) as error:
        analyze(f"""
            class Counter:
                value: int32
                static fn zero() -> Counter:
                    return Counter(0)
                fn new(value: int32, other: Option[Counter] = None):
                    self.value = value
                    if value > 1:
                        return {value}
            """)
    (found,) = error.value.exceptions
    assert found.code == "E0378"
    assert "A constructor returns the new object, and no other value" in str(found)
    assert "static method" in found.help


def test_constructor_rejects_another_declared_type_without_a_return() -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze("""
            class Counter:
                value: int32
                fn new(value: int32) -> int64:
                    self.value = value
            """)
    assert [(item.code, str(item).split(": ", 1)[1].split(" at ")[0]) for item in error.value.exceptions] == [
        ("E0378", "Constructor 'new' must return its class type")
    ]


def test_constructor_returns_self_or_nothing() -> None:
    analyze("""
        class Counter:
            value: int32
            fn new(value: int32):
                fn twice(x: int32) -> int32:
                    return x * 2
                self.value = twice(value)
                if value > 1:
                    return self
                else if value > 0:
                    return
                self.value := 0
                return self
        """)
