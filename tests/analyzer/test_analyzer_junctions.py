from pathlib import Path
from textwrap import dedent

import pytest

from conftest import find_all, find_first
from src.analyzer import SemanticAnalyzer
from src.analyzer.types import BOOL, INT32, STRING
from src.lexer import Lexer
from src.module_compiler import analyze_module_graph
from src.module_graph import load_module_graph
from src.parser import ASTType, Parser


def analyze(source: str):
    tokens = Lexer("junctions.sl", dedent(source).splitlines()).tokenize()
    return SemanticAnalyzer(Parser(tokens).parse()).analyze()


def test_analyzer_infers_heterogeneous_junction_members_and_contextual_empty() -> None:
    result = analyze(
        """
        fn main() -> None:
            let mixed: any[int32, string] = any(1, 'x')
            let empty: all[int32] = all()
        """
    )

    junctions = find_all(result, ASTType.JUNCTION_LITERAL)
    junction_types = [result["node_types"][id(node)].name for node in junctions]

    assert junction_types == ["any[int32, string]", "all[int32]"]
    assert junctions[0].metadata["junction_resolved_member_types"] == (INT32, STRING)
    assert junctions[1].metadata["junction_resolved_member_types"] == ()


def test_analyzer_rejects_empty_junction_without_type_context() -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze(
            """
            fn main() -> None:
                let empty = any()
            """
        )

    assert any("requires an expected type" in str(item) for item in error.value.exceptions)


def test_analyzer_rejects_junction_member_outside_annotation_types() -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze(
            """
            fn main() -> None:
                let invalid: any[int32] = any('text')
            """
        )

    assert any("not allowed by any[int32]" in str(item) for item in error.value.exceptions)


def test_analyzer_checks_later_junction_alternative_after_protocol_mismatch() -> None:
    result = analyze(
        """
        protocol HasValue:
            fn current(self) -> int32

        class Counter:
            pub fn current(self) -> int32:
                return 7

        fn main() -> None:
            let values: any[HasValue, int32] = any(1, Counter())
            let narrow: any[int32] = any(2)
            let widened: any[HasValue, int32] = narrow
        """
    )

    junctions = find_all(result, ASTType.JUNCTION_LITERAL)
    assert tuple(str(member) for member in junctions[0].metadata["junction_resolved_member_types"]) == (
        "int32",
        "HasValue",
    )
    assert result["node_types"][id(junctions[0])].name == "any[HasValue, int32]"


def test_analyzer_rejects_member_after_all_junction_alternatives_fail() -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze(
            """
            protocol HasValue:
                fn current(self) -> int32

            fn main() -> None:
                let values: any[HasValue, string] = any(1)
            """
        )

    assert any("not allowed by any[HasValue, string]" in str(item) for item in error.value.exceptions)


def test_analyzer_rejects_junction_tuple_protocol_retype_before_codegen() -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze(
            """
            protocol HasValue:
                fn current(self) -> int32

            class Counter:
                pub fn current(self) -> int32:
                    return 7

            fn main() -> None:
                let item: tuple[Counter, int32] = (Counter(), 1)
                let inner: all[tuple[Counter, int32]] = all(item)
                let values: any[all[tuple[HasValue, int32]]] = any(inner)
            """
        )

    assert any("not allowed by" in str(item) for item in error.value.exceptions)


def test_analyzer_rejects_direct_tuple_protocol_member_before_codegen() -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze(
            """
            protocol HasValue:
                fn current(self) -> int32

            class Counter:
                pub fn current(self) -> int32:
                    return 7

            fn main() -> None:
                let item: tuple[Counter, int32] = (Counter(), 1)
                let values: any[tuple[HasValue, int32]] = any(item)
            """
        )

    assert any("not allowed by" in str(item) for item in error.value.exceptions)


def test_analyzer_rejects_assignment_requiring_unsupported_junction_retype() -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze(
            """
            protocol HasValue:
                fn current(self) -> int32

            class Counter:
                pub fn current(self) -> int32:
                    return 7

            fn main() -> None:
                let item: tuple[Counter, int32] = (Counter(), 1)
                let source: all[tuple[Counter, int32]] = all(item)
                let values: all[tuple[HasValue, int32]] = source
            """
        )

    assert any("Cannot assign" in str(item) for item in error.value.exceptions)


def test_analyzer_rejects_inherited_generic_junction_layout_widening() -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze(
            """
            class Base[T]:
                stored: T

                fn new(stored: T):
                    self.stored = stored

            class Child(Base[int32]):
                fn new(stored: int32):
                    super(stored)

            fn main() -> None:
                let narrow: all[Child] = all(Child(7))
                let widened: any[all[Base[int64]]] = any(narrow)
            """
        )

    assert any("not allowed by" in str(item) for item in error.value.exceptions)


@pytest.mark.parametrize(
    ("source_type", "target_type", "value"),
    [
        ("tuple[Child, int32]", "tuple[Base[int64], int32]", "(Child(7), int32(1))"),
        ("Result[Child, int32]", "Result[Base[int64], int32]", "Ok(Child(7))"),
    ],
)
def test_analyzer_rejects_generic_layout_widening_in_junction_containers(
    source_type: str, target_type: str, value: str
) -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze(
            f"""
            class Base[T]:
                stored: T

                fn new(stored: T):
                    self.stored = stored

            class Child(Base[int32]):
                fn new(stored: int32):
                    super(stored)

            fn main() -> None:
                let item: {source_type} = {value}
                let narrow: all[{source_type}] = all(item)
                let widened: any[all[{target_type}]] = any(narrow)
            """
        )

    assert any("not allowed by" in str(item) for item in error.value.exceptions)


def test_analyzer_rejects_result_error_class_to_protocol_junction_retype() -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze(
            """
            protocol HasValue:
                fn current(self) -> int32

            class Counter:
                pub fn current(self) -> int32:
                    return 7

            fn main() -> None:
                let failure: Result[int32, Counter] = Err(Counter())
                let inner: all[Result[int32, Counter]] = all(failure)
                let values: any[all[Result[int32, HasValue]]] = any(inner)
            """
        )

    assert any("not allowed by" in str(item) for item in error.value.exceptions)


def test_analyzer_allows_none_in_optional_junction_member() -> None:
    analyze(
        """
        fn main() -> None:
            let values: any[Option[int32]] = any(None)
        """
    )


def test_analyzer_rejects_nested_none_to_option_retype() -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze(
            """
            fn main() -> None:
                let inner = all(None)
                let values: any[all[Option[int32]]] = any(inner)
            """
        )

    assert any("not allowed by" in str(item) for item in error.value.exceptions)


def test_analyzer_rejects_option_junction_retype_without_lowering() -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze(
            """
            fn main() -> None:
                let raw: any[int32] = any(1)
                let source: Option[any[int32]] = raw
                let widened: Option[any[int64]] = source
            """
        )

    assert any("Cannot assign" in str(item) for item in error.value.exceptions)


def test_analyzer_rejects_range_element_widening_before_codegen() -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze(
            """
            fn main() -> None:
                let source: range[int32] = 1..=3
                let inner: all[range[int32]] = all(source)
                let values: any[all[range[int64]]] = any(inner)
            """
        )

    assert any("not allowed by" in str(item) for item in error.value.exceptions)


def test_analyzer_rejects_union_member_without_junction_type_ops() -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze(
            """
            fn main() -> None:
                let value: Union[int32, int64] = 42
                let values: any[Union[int32, int64]] = any(value)
            """
        )

    assert any("not supported as a junction member" in str(item) for item in error.value.exceptions)


def test_analyzer_rejects_iterator_retype_without_element_type_ops() -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze(
            """
            fn main() -> None:
                let source: Iterator[int32] = iter([1])
                let values: any[Iterator[int32]] = any(source)
                let widened: any[Iterator[complex]] = values
            """
        )

    assert any("Cannot assign" in str(item) for item in error.value.exceptions)


def test_analyzer_distributes_binary_operations_over_junction_members() -> None:
    result = analyze(
        """
        fn main() -> None:
            let values: any[int32] = any(1, 2)
            let sums: any[int32] = values + 10
        """
    )

    sums = next(node for node in result["body"][0].children if getattr(node.value, "name", None) == "sums")
    assert result["node_types"][id(sums.children[0])].name == "any[int32]"


def test_analyzer_infers_generic_parameter_from_junction_argument() -> None:
    result = analyze(
        """
        fn accept[T](values: any[T]) -> None:
            return None

        fn main() -> None:
            accept(any(1, 2))
        """
    )
    call = find_first(result, ASTType.CALL_EXPRESSION)

    assert call is not None
    assert call.metadata["resolved_type_arguments"] == (INT32,)


def test_analyzer_rejects_generic_inference_from_heterogeneous_junction() -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze(
            """
            fn accept[T](values: any[T]) -> None:
                return None

            fn main() -> None:
                accept(any(1, 'x'))
            """
        )

    assert any("heterogeneous junction" in str(item) for item in error.value.exceptions)


def test_analyzer_infers_multiple_generic_types_from_junction_members() -> None:
    result = analyze(
        """
        fn accept[T, U](values: any[T, U]) -> None:
            return None

        fn main() -> None:
            accept(any(1, 'x', 2))
        """
    )
    call = next(node for node in find_all(result, ASTType.CALL_EXPRESSION) if node.value == "accept")

    assert call.metadata["resolved_type_arguments"] == (INT32, STRING)


def test_analyzer_infers_generic_junction_alternative_regardless_of_member_order() -> None:
    result = analyze(
        """
        fn accept[T](values: any[T, string]) -> None:
            return None

        fn main() -> None:
            accept(any('x', 1))
        """
    )
    call = next(node for node in find_all(result, ASTType.CALL_EXPRESSION) if node.value == "accept")

    assert call.metadata["resolved_type_arguments"] == (INT32,)


def test_analyzer_resolves_lowercase_type_in_generic_function_value() -> None:
    result = analyze(
        """
        class widget:
            pub value: int32 = 1

        fn identity[T](value: T) -> T:
            return value

        fn main() -> None:
            let f = identity[widget]
        """
    )
    declaration = next(node for node in find_all(result, ASTType.VARIABLE_DECLARATION) if node.value.name == "f")
    reference = declaration.children[0]

    assert reference.type == ASTType.IDENTIFIER
    assert reference.metadata["resolved_type_arguments"][0].name == "widget"


def test_analyzer_preserves_nested_lowercase_generic_type_arguments() -> None:
    result = analyze(
        """
        class gadget:
            pub value: int32 = 7

        class widget[T]:
            pub value: T

            fn new(value: T) -> widget[T]:
                self.value = value
                return self

        fn identity[T](value: T) -> T:
            return value

        fn main() -> None:
            let callback = identity[widget[gadget]]
        """
    )
    declaration = next(node for node in find_all(result, ASTType.VARIABLE_DECLARATION) if node.value.name == "callback")

    assert str(declaration.children[0].metadata["resolved_type_arguments"][0]) == "widget[gadget]"


def test_analyzer_rejects_multi_index_parsed_as_generic_arguments() -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze(
            """
            fn main() -> None:
                let values: any[int32] = any(1)
                let i: int32 = 0
                let j: int32 = 0
                let bad = values[i, j]
            """
        )

    assert any("Type arguments require a function" in str(item) for item in error.value.exceptions)


def test_analyzer_rejects_value_variable_as_generic_type_argument() -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze(
            """
            fn identity[T](value: T) -> T:
                return value

            fn main() -> None:
                let i: int32 = 0
                let callback = identity[i]
            """
        )

    assert any("type argument" in str(item).lower() for item in error.value.exceptions)


def test_analyzer_rejects_value_variable_in_nested_generic_type_argument() -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze(
            """
            class widget[T]:
                pub value: T

            fn identity[T](value: T) -> T:
                return value

            fn main() -> None:
                let i: int32 = 0
                let callback = identity[widget[i]]
            """
        )

    assert any("type argument" in str(item).lower() for item in error.value.exceptions)


@pytest.mark.parametrize("call", ["actions[int32]", "actions[int32, string]", "box.actions[int32]", "box.actions[None]"])
def test_analyzer_rejects_type_arguments_on_callable_junction(call: str) -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze(
            f"""fn increment(value: int32) -> int32:
    return value + 1

class Box:
    pub actions: any[Callable[int32, int32]] = any(increment)

fn main() -> None:
    let box = Box()
    let actions: any[Callable[int32, int32]] = any(increment)
    print({call}(5))
"""
        )

    assert any("Callable junctions do not accept type arguments" in str(item) for item in error.value.exceptions)


@pytest.mark.parametrize(
    ("declaration", "box_declaration"),
    [
        ("class Box:\n    pub actions: any[Callable[int32, int32]] = any(increment)", "let box = Box()"),
        (
            "protocol HasActions:\n    actions: any[Callable[int32, int32]]\n"
            "class Box:\n    pub actions: any[Callable[int32, int32]] = any(increment)",
            "let box: HasActions = Box()",
        ),
        ("record Box:\n    actions: any[Callable[int32, int32]]", "let box = Box { actions: any(increment) }"),
    ],
)
def test_analyzer_rejects_type_arguments_on_junction_field(declaration: str, box_declaration: str) -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze(
            f"""fn increment(value: int32) -> int32:
    return value + 1

{declaration}

fn main() -> None:
    {box_declaration}
    let copy = box.actions[int32]
"""
        )

    assert any("Type arguments require a function" in str(item) for item in error.value.exceptions)


def test_analyzer_rejects_type_arguments_on_module_junction_field(tmp_path: Path) -> None:
    (tmp_path / "actions.sl").write_text(
        "fn increment(value: int32) -> int32:\n    return value + 1\n"
        "export let choices: any[Callable[int32, int32]] = any(increment)\n",
        encoding="utf-8",
    )
    entry = tmp_path / "main.sl"
    source = "import actions\nfn main() -> None:\n    let copy = actions.choices[int32]\n"
    entry.write_text(source, encoding="utf-8")
    graph = load_module_graph(entry, Parser(Lexer(str(entry), source.splitlines()).tokenize()).parse())

    with pytest.raises(ExceptionGroup) as error:
        analyze_module_graph(graph)

    assert any("Type arguments require a function" in str(item) for item in error.value.exceptions)


def test_analyzer_rejects_different_callable_junction_defaults() -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze(
            """
            fn one(value: int32 = 1) -> int32:
                return value

            fn two(value: int32 = 2) -> int32:
                return value

            fn main() -> None:
                let actions = any(one, two)
                print(actions())
            """
        )

    assert any("identical defaults" in str(item) for item in error.value.exceptions)


def test_analyzer_rejects_incompatible_named_callable_junction_parameters() -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze(
            """
            fn first(left: int32, right: int32) -> int32:
                return left * 10 + right

            fn second(right: int32, left: int32) -> int32:
                return left * 10 + right

            fn main() -> None:
                let actions = any(first, second)
                print(actions(left=1, right=2))
            """
        )

    assert any("parameter names" in str(item) for item in error.value.exceptions)


def test_analyzer_rejects_generic_inference_from_empty_junction() -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze(
            """
            fn accept[T](values: any[T]) -> None:
                return None

            fn main() -> None:
                accept(any())
            """
        )

    assert any("Could not infer type parameter 'T'" in str(item) for item in error.value.exceptions)


def test_analyzer_allows_empty_junction_when_another_argument_binds_type() -> None:
    result = analyze(
        """
        fn accept[T](value: T, choices: any[T]) -> None:
            return None

        fn main() -> None:
            accept(1, any())
        """
    )
    call = next(node for node in find_all(result, ASTType.CALL_EXPRESSION) if node.value == "accept")

    assert call.metadata["resolved_type_arguments"] == (INT32,)


def test_empty_junction_gets_parameter_context_inside_call_spread() -> None:
    analyze("""
        fn consume(value: any[int32]) -> None:
            return None
        fn main() -> None:
            consume(...(any(),))
    """)


@pytest.mark.parametrize("receiver", ["box", "optional"])
def test_empty_junction_spread_gets_method_parameter_context(receiver: str) -> None:
    access = "?." if receiver == "optional" else "."
    analyze(f"""class Box:
    pub fn consume(self, value: any[int32]) -> int32:
        return 7
fn main() -> None:
    let box = Box()
    let optional: Option[Box] = box
    let result = {receiver}{access}consume(...(any(),))
""")


def test_analyzer_infers_generic_class_before_visiting_empty_junction_argument() -> None:
    result = analyze(
        """
        class Box[T]:
            pub value: T

            fn new(value: T, choices: any[T]) -> Box[T]:
                self.value = value
                return self

        fn main() -> None:
            let box = Box(1, any())
        """
    )
    call = next(node for node in find_all(result, ASTType.CALL_EXPRESSION) if node.value == "Box")

    assert call.metadata["resolved_type_arguments"] == (INT32,)


def test_analyzer_distributes_protocol_method_arguments() -> None:
    result = analyze(
        """
        protocol Adder:
            fn add(self, amount: int32) -> int32

        class Counter:
            pub fn add(self, amount: int32) -> int32:
                return amount + 1

        fn main() -> None:
            let counter: Adder = Counter()
            let values = counter.add(any(1, 2))
        """
    )

    call = next(node for node in find_all(result, ASTType.CALL_EXPRESSION) if node.value == "add")
    assert result["node_types"][id(call)].name == "any[int32, int32]"


def test_analyzer_preserves_nested_junction_argument_modes_in_scalar_method_result() -> None:
    result = analyze(
        """
        protocol Adder:
            fn add(self, amount: int32) -> int32

        class Counter:
            pub fn add(self, amount: int32) -> int32:
                return amount + 1

        fn main() -> None:
            let counter: Adder = Counter()
            let values = counter.add(any(all(1, 2), all(3, 4)))
        """
    )
    call = next(node for node in find_all(result, ASTType.CALL_EXPRESSION) if node.value == "add")

    assert result["node_types"][id(call)].name == "any[all[int32, int32], all[int32, int32]]"


def test_analyzer_combines_nested_junction_argument_modes_at_same_level() -> None:
    result = analyze(
        """fn add(left: int32, right: int32) -> int32:
    return left + right

fn main() -> None:
    let left: any[all[int32]] = any(all(1, 2))
    let right: all[any[int32]] = all(any(10, 20))
    let values = add(left, right)
"""
    )
    call = next(node for node in find_all(result, ASTType.CALL_EXPRESSION) if node.value == "add")

    assert result["node_types"][id(call)].name == "any[all[int32]]"


def test_analyzer_preserves_nested_argument_mode_on_junction_receiver() -> None:
    result = analyze(
        """
        class Counter:
            pub fn add(self, amount: int32) -> int32:
                return amount + 1

        fn main() -> None:
            let counters: any[Counter] = any(Counter())
            let values = counters.add(all(1, 2))
        """
    )
    call = next(node for node in find_all(result, ASTType.CALL_EXPRESSION) if node.value == "add")

    assert result["node_types"][id(call)].name == "any[all[int32, int32]]"


def test_analyzer_resolves_empty_nested_junction_from_unique_alternative() -> None:
    result = analyze(
        """
        fn main() -> None:
            let nested: any[all[int32], int32] = any(all(), 1)
        """
    )

    nested = next(node for node in find_all(result, ASTType.JUNCTION_LITERAL) if not node.children)
    assert result["node_types"][id(nested)].name == "all[int32]"


def test_analyzer_distributes_not_over_boolean_junction() -> None:
    result = analyze(
        """
        fn main() -> None:
            let flags: any[bool] = any(true, false)
            let inverted: any[bool] = not flags
            let collapsed: bool = not flags
        """
    )

    unary = find_first(result, ASTType.UNARY_EXPRESSION)
    assert unary is not None
    assert result["node_types"][id(unary)].name == "any[bool]"


def test_analyzer_accepts_boolean_junction_in_ternary_condition() -> None:
    result = analyze(
        """
        fn main() -> None:
            let value: int32 = any(true, false) ? 1 : 2
        """
    )

    ternary = find_first(result, ASTType.TERNARY_EXPRESSION)
    assert ternary is not None
    assert result["node_types"][id(ternary)].name == "int32"


def test_analyzer_passes_declared_junction_type_to_ternary_branches() -> None:
    result = analyze(
        """
        fn main() -> None:
            let values: any[int32] = true ? any() : any(1)
        """
    )
    ternary = find_first(result, ASTType.TERNARY_EXPRESSION)

    assert ternary is not None
    assert result["node_types"][id(ternary)].name == "any[int32]"


def test_analyzer_rejects_ternary_junction_branch_outside_declared_members() -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze(
            """
            fn main() -> None:
                let strings: any[string] = any('wrong')
                let numbers: any[int32] = any(1)
                let invalid: any[int32] = true ? strings : numbers
            """
        )

    assert any("Cannot initialize" in str(item) or "Cannot assign" in str(item) for item in error.value.exceptions)


def test_analyzer_rejects_printing_unsupported_junction_members() -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze(
            """
            fn main() -> None:
                let value: Option[complex] = complex(1.0, 2.0)
                let values: any[Option[complex]] = any(value)
                print(values)
            """
        )

    assert any("print does not support junction member type" in str(item) for item in error.value.exceptions)


def test_analyzer_print_accepts_scalar_result_from_junction_call() -> None:
    result = analyze(
        """
        fn pair(values: any[int32]) -> tuple[int32, int32]:
            return (1, 2)

        fn main() -> None:
            let values: any[int32] = any(7)
            print(pair(values))
        """
    )

    call = next(node for node in find_all(result, ASTType.CALL_EXPRESSION) if node.value == "pair")
    assert result["node_types"][id(call)].name == "tuple[int32, int32]"


def test_analyzer_collapses_nested_boolean_junctions_in_boolean_contexts() -> None:
    result = analyze(
        """
        fn main() -> None:
            let flags: any[bool] = any(true, false)
            let nested: any[all[bool]] = any(all(true, false))
            let collapsed: bool = nested
            if flags:
                print(collapsed)
            let selected: int32 = flags ? 1 : 2
        """
    )

    declarations = find_all(result, ASTType.VARIABLE_DECLARATION)
    types = {node.value.name: result["node_types"][id(node)] for node in declarations}
    assert types["collapsed"] == BOOL
    assert types["selected"] == INT32


def test_analyzer_distributes_function_calls_over_junction_arguments() -> None:
    result = analyze(
        """
        fn increment(value: int32) -> int32:
            return value + 1

        fn main() -> None:
            let values: any[int32] = any(1, 2)
            let incremented: any[int32] = increment(values)
        """
    )
    call = next(node for node in find_all(result, ASTType.CALL_EXPRESSION) if node.value == "increment")

    assert result["node_types"][id(call)].name == "any[int32]"
    assert call.metadata["junction_distributed_arguments"] == (0,)


def test_analyzer_accepts_scalar_field_writes_to_junction_receivers() -> None:
    result = analyze(
        """
        class Counter:
            value: int32 = 0

        fn main() -> None:
            let counters: any[Counter] = any(Counter(), Counter())
            counters.value := 7
        """
    )
    assignment = find_first(result, ASTType.ASSIGNMENT_EXPRESSION)

    assert assignment is not None
    assert assignment.metadata["junction_member_write_plan"]


def test_analyzer_rejects_junction_valued_field_writes() -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze(
            """
            class Counter:
                value: int32 = 0

            fn main() -> None:
                let counters: any[Counter] = any(Counter(), Counter())
                counters.value := any(1, 2)
            """
        )

    assert any("Junction-valued assignment" in str(item) for item in error.value.exceptions)


def test_analyzer_forms_product_for_junction_receiver_and_method_arguments() -> None:
    result = analyze(
        """
        class Counter:
            value: int32 = 0

            pub fn add(self, amount: int32) -> int32:
                return self.value + amount

        fn main() -> None:
            let counters: any[Counter] = any(Counter(), Counter())
            let values = counters.add(any(10, 20))
        """
    )
    call = next(node for node in find_all(result, ASTType.CALL_EXPRESSION) if node.value == "add")
    result_type = result["node_types"][id(call)]

    assert result_type.name == "any[int32, int32]"


def test_analyzer_rejects_incompatible_junction_method_signatures() -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze(
            """
            class First:
                pub fn convert(self, value: int32) -> int32:
                    return value

            class Second:
                pub fn convert(self, value: int64) -> int64:
                    return value

            fn main() -> None:
                let objects: any[First, Second] = any(First(), Second())
                let results = objects.convert(1)
            """
        )

    assert any("compatible signatures" in str(item) for item in error.value.exceptions)


def test_analyzer_accepts_protocol_member_reads_and_calls_on_junctions() -> None:
    result = analyze(
        """
        protocol Container:
            value: int32
            fn get(self) -> int32

        class Box:
            pub value: int32 = 4
            pub fn get(self) -> int32:
                return self.value

        fn main() -> None:
            let values: any[Container] = any(Box())
            let current = values.value
            let result = values.get()
        """
    )

    declarations = find_all(result, ASTType.VARIABLE_DECLARATION)
    types = {node.value.name: result["node_types"][id(node)] for node in declarations}
    assert types["current"].name == "any[int32]"
    assert types["result"].name == "any[int32]"


def test_analyzer_infers_protocol_junction_member_types() -> None:
    result = analyze(
        """
        protocol Container:
            value: int32

        class Box:
            pub value: int32 = 1

        fn wrap(value: Container) -> any[Container]:
            return any(value)

        fn main() -> None:
            let wrapped = wrap(Box())
        """
    )

    declaration = find_first(result, ASTType.VARIABLE_DECLARATION)
    assert declaration is not None
    assert result["node_types"][id(declaration)].name == "any[Container]"


def test_analyzer_accepts_nested_junction_method_dispatch() -> None:
    result = analyze(
        """
            class Counter:
                pub fn current(self) -> int32:
                    return 1

            fn main() -> None:
                let counters: any[any[Counter]] = any(any(Counter()))
                let values = counters.current()
            """
    )

    declaration = next(node for node in find_all(result, ASTType.VARIABLE_DECLARATION) if node.value.name == "values")
    assert result["node_types"][id(declaration)].name == "any[any[int32]]"


def test_analyzer_rejects_nested_defaults_from_distinct_modules(tmp_path: Path) -> None:
    for name, type_name, result in (("left", "First", 1), ("right", "Second", 2)):
        (tmp_path / f"{name}.sl").write_text(
            f"""fn default_value() -> int32:
    return {result}

export class {type_name}:
    pub fn value(self, amount: int32 = default_value()) -> int32:
        return amount
""",
            encoding="utf-8",
        )
    entry = tmp_path / "main.sl"
    source = """from left import First
from right import Second

fn main() -> None:
    let nested: any[all[First, Second]] = any(all(First(), Second()))
    print(nested.value())
"""
    entry.write_text(source, encoding="utf-8")
    graph = load_module_graph(entry, Parser(Lexer(str(entry), source.splitlines()).tokenize()).parse())

    with pytest.raises(ExceptionGroup) as error:
        analyze_module_graph(graph)

    assert any(
        "Junction methods require identical defaults for omitted arguments" in str(item)
        for item in error.value.exceptions
    )


def test_analyzer_accepts_nested_defaults_from_shared_import(tmp_path: Path) -> None:
    (tmp_path / "shared.sl").write_text("export fn default_value() -> int32:\n    return 1\n", encoding="utf-8")
    for name, type_name in (("left", "First"), ("right", "Second")):
        (tmp_path / f"{name}.sl").write_text(
            f"""from shared import default_value

export class {type_name}:
    pub fn value(self, amount: int32 = default_value()) -> int32:
        return amount
""",
            encoding="utf-8",
        )
    entry = tmp_path / "main.sl"
    source = """from left import First
from right import Second

fn main() -> None:
    let nested: any[all[First, Second]] = any(all(First(), Second()))
    print(nested.value())
"""
    entry.write_text(source, encoding="utf-8")
    graph = load_module_graph(entry, Parser(Lexer(str(entry), source.splitlines()).tokenize()).parse())

    assert analyze_module_graph(graph)


def test_analyzer_accepts_writes_to_temporary_junction_receivers() -> None:
    result = analyze(
        """
            class Counter:
                value: int32 = 0

            fn main() -> None:
                any(Counter()).value := 1
            """
    )

    assignment = find_first(result, ASTType.ASSIGNMENT_EXPRESSION)
    assert assignment is not None
    assert assignment.metadata.get("junction_member_write_plan")


@pytest.mark.parametrize(
    ("declaration", "mutation"),
    (
        ("let lists: any[list[int32]] = any([1], [2])", "lists.append(3)"),
        ("let arrays: any[array[int32, 1]] = any(![1])", "arrays.set(0, 2)"),
        ("let maps: any[map[int32, int32]] = any({1: 2})", "maps.set(1, 3)"),
        ("let nested: any[all[list[int32]]] = any(all([1]))", "nested.append(2)"),
    ),
)
def test_analyzer_rejects_mutating_collection_junction_members(declaration: str, mutation: str) -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze(f"fn main() -> None:\n    {declaration}\n    {mutation}\n")

    assert any("Cannot mutate frozen collection members of a junction" in str(item) for item in error.value.exceptions)


def test_analyzer_rejects_postfix_on_constant_junction() -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze("fn main() -> None:\n    const values: any[int32] = any(1)\n    values++\n")

    assert any("Postfix increment requires mutable junction identifier" in str(item) for item in error.value.exceptions)


def test_analyzer_rejects_postfix_on_constant_junction_field() -> None:
    with pytest.raises(ExceptionGroup) as error:
        analyze(
            """class Holder:
    pub const values: any[int32] = any(1)

fn main() -> None:
    let holder: Holder = Holder()
    holder.values++
"""
        )

    assert any("Postfix increment requires mutable junction field" in str(item) for item in error.value.exceptions)


def test_analyzer_types_power_compound_on_junction_fields() -> None:
    source = """class Ratio:
    pub value: float64 = 1.5

fn main() -> None:
    let ratios: any[Ratio] = any(Ratio())
    ratios.value **= 2
"""
    tokens = Lexer("junctions.sl", source.splitlines()).tokenize()
    ast = Parser(tokens).parse()
    result = SemanticAnalyzer(ast).analyze()

    literal = find_first(ast, ASTType.INTEGER_LITERAL)
    assert str(result["node_types"][id(literal)]) == "float64"
