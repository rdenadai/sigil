"""Semantic visitors for callable expressions."""

from __future__ import annotations

from copy import deepcopy
from typing import Any

from src.analyzer.core_methods import NEW_FROM_FIELDS
from src.analyzer.iterables import iterated_element
from src.analyzer.open_literals import without_call_parameters
from src.analyzer.open_types import is_open
from src.analyzer.regex_patterns import PatternError, check_pattern
from src.analyzer.schema import SemanticError, TypeMismatchError
from src.analyzer.standard import FLOAT_MODULES, called_form, result_member
from src.analyzer.symbols import (
    ClassSymbol,
    FunctionSymbol,
    ProtocolSymbol,
    RefinementSymbol,
    VariableSymbol,
    qualified_codegen_name,
)
from src.analyzer.types import (
    CALLABLE,
    BOOL,
    ClassType,
    CollectionType,
    INT32,
    INT8,
    INT64,
    IteratorType,
    NONE,
    FunctionType,
    GenericType,
    OptionType,
    PrimitiveType,
    ProtocolType,
    RangeType,
    ResultType,
    TupleType,
    TypeParameterType,
    SemanticType,
    UnknownType,
    can_assign,
)
from src.lexer.scanners import decode_string_value
from src.parser.schema import ASTFunctionDeclaration, ASTNode, ASTType, ASTTypeValue


# The builtins that read their first argument as an iterator.
_STAGES = frozenset({"take", "skip", "transform", "filter", "to_list", "reduce", "each"})
_PRIORITY_QUEUE = qualified_codegen_name("std.data.collections.queues", "PriorityQueue")
_COMPILE_PATTERN = qualified_codegen_name("std.formats.regex", "compile")


class CallableAnalyzerMixin:
    """Analyze calls, constructors, and super dispatch."""

    def _nested_result_context(self, semantic_type: SemanticType | None) -> ResultType | None:
        if isinstance(semantic_type, ResultType):
            return semantic_type
        if isinstance(semantic_type, OptionType):
            return self._nested_result_context(semantic_type.inner)
        return None

    def _becomes_constructor_call(self: Any, node: ASTNode, symbol: ClassSymbol) -> bool:
        """Turn `Door.new(1)`, where ``node`` names the class, into `Door(1)`."""
        call = node.children[0] if node.type == ASTType.CLASS_MEMBER_ACCESS and node.children else None
        if (
            call is None
            or node.value == "self"
            or call.type != ASTType.CALL_EXPRESSION
            or call.value != "new"
            or "type_arguments" in call.metadata
            or self._find_method(symbol, "new") is None
        ):
            return False
        node.type, node.children = ASTType.CALL_EXPRESSION, call.children
        node.metadata["resolved_symbol"] = symbol
        return True

    def _becomes_queue_call(self: Any, node: ASTNode, symbol: ClassSymbol) -> bool:
        """Turn `PriorityQueue[T](items, by=f)` into `PriorityQueue[T].ranked(items, by=f)`.

        The type that `by` gives is a type parameter of that method: the class has none for it, and no constructor can.
        """
        if symbol.unique_name != _PRIORITY_QUEUE or node.type != ASTType.CALL_EXPRESSION:
            return False
        if "type_arguments" not in node.metadata:
            help_text = "Write `PriorityQueue[T](...)`, with a type in place of T"
            self._raise_error("PriorityQueue expects 1 type argument, got 0", node, code="E0372", help=help_text)
        call = ASTNode(ASTType.CALL_EXPRESSION, "ranked", node.children, node.token, {"with_fallback": True})
        names = [child.value if child.type == ASTType.NAMED_ARGUMENT else None for child in node.children]
        if "by" not in names and names[1:2] != [None]:
            item = ASTFunctionDeclaration("<lambda>", [ASTTypeValue("item", None)], None)
            same = [ASTNode(ASTType.IDENTIFIER, "item", token=node.token)]
            order = ASTNode(ASTType.LAMBDA_EXPRESSION, item, same, node.token)
            call.children.append(ASTNode(ASTType.NAMED_ARGUMENT, "by", [order], node.token))
        node.type, node.children = ASTType.CLASS_MEMBER_ACCESS, [call]
        return True

    def _visit_CallExpression(self, node: ASTNode) -> ASTNode:
        """Analyze a call expression and bind its arguments."""
        if node.value == "super":
            if not self._class_stack or len(self._class_stack[-1].mro) < 2:
                self._raise_error("super is only valid in a derived constructor", node, code="E0371")
            if not self._function_return_types or self._current_function_name != "new":
                self._raise_error("super is only valid in a constructor", node, code="E0371")
            parent_name = self._class_stack[-1].mro[1]
            parent = self._class_stack[-1].owner(parent_name)
            constructor = parent.methods.get("new") if isinstance(parent, ClassSymbol) else None
            if constructor is None and len(self._class_stack[-1].bases) == 1:
                self._raise_error("Parent class has no constructor", node, code="E0378")
            if len(self._class_stack[-1].bases) > 1:
                self._check_super_pool(node)
            elif constructor is not None:
                bindings = self._base_type_bindings(self._class_stack[-1], self._class_stack[-1].bases[0])
                signature = self._substitute_type(constructor.type, bindings)
                if bindings and any(signature.defaults):
                    node.metadata["default_type_substitutions"] = bindings
                self._check_call(node, signature, bound=True)
                self._check_contract_call(node, constructor)  # type: ignore[attr-defined]
                self._check_effects(signature.effects, node)
            self._record_type(node, NONE)
            return node
        if node.value == NEW_FROM_FIELDS:
            return self._visit_new_from_fields(node)  # type: ignore[attr-defined]
        symbol = node.metadata.get("resolved_symbol") or self.current_scope.lookup(str(node.value))
        if symbol is not None:
            node.metadata["resolved_symbol"] = symbol
        if isinstance(symbol, RefinementSymbol):
            return self._visit_refinement_call(node, node, symbol)  # type: ignore[attr-defined]
        is_builtin_call = isinstance(symbol, FunctionSymbol) and symbol.is_builtin
        if isinstance(symbol, ClassSymbol) and self._becomes_queue_call(node, symbol):
            return self.visit(node)  # type: ignore[attr-defined]
        if isinstance(symbol, ClassSymbol):
            if symbol.codegen_name is not None:
                node.metadata["codegen_name"] = symbol.codegen_name
            if symbol.is_abstract:
                self._raise_error(f"Cannot construct abstract class '{symbol.name}'", node, code="E0377")
            constructor = symbol.methods.get("new")
            if constructor is not None:
                signature = self._specialize_class_call(node, constructor.type, symbol)
                self._bind_call_arguments(node, signature, bound=True)
                self._check_contract_call(node, constructor)  # type: ignore[attr-defined]
                self._check_effects(signature.effects, node)
            elif self._unset_field(symbol) is not None:  # type: ignore[attr-defined]
                self._raise_error(f"Class '{node.value}' has required fields but no constructor", node, code="E0378")
            elif symbol.type_parameters:
                signature = self._specialize_class_call(node, FunctionType("new"), symbol)
                self._bind_call_arguments(node, signature, bound=True)
            else:
                self._bind_call_arguments(node, FunctionType("new"), bound=True)
            self._check_effects(self._class_initializer_effects(symbol), node)
            type_arguments = tuple(node.metadata.get("resolved_type_arguments", ()))
            self._record_type(node, GenericType(symbol.type, type_arguments) if type_arguments else symbol.type)
            return node
        if symbol is None or not isinstance(symbol, (FunctionSymbol, VariableSymbol)):
            self._reject_handle_type_value(symbol, node)  # type: ignore[attr-defined]
            self._raise_error(f"Unknown callable '{node.value}'", node, code="E0361")
        if isinstance(symbol, FunctionSymbol) and isinstance(symbol.declaration, ASTNode):
            if symbol.declaration.metadata.get("local_function"):
                node.metadata["local_function"] = True
            node.metadata["function_declaration_id"] = id(symbol.declaration)
        if isinstance(symbol, FunctionSymbol) and symbol.codegen_name is not None:
            node.metadata["codegen_name"] = symbol.codegen_name
        if isinstance(symbol, VariableSymbol) and isinstance(symbol.type, PrimitiveType) and symbol.type == CALLABLE:
            self._raise_error(f"Callable '{node.value}' is missing a signature", node, TypeMismatchError, code="E0364")
        signature = symbol.type
        if not isinstance(signature, FunctionType) and isinstance(symbol, FunctionSymbol):
            signature = symbol.signature
        if not isinstance(signature, FunctionType):
            self._require_known(signature)  # type: ignore[attr-defined]
            self._raise_error(f"'{node.value}' is not callable", node, code="E0364")
        expected_result = self._nested_result_context(self._expected_expression_type)
        builtin_integer_snapshots = {}
        len_receiver = None
        if isinstance(symbol, FunctionSymbol) and symbol.is_builtin:
            if node.value == "hash":
                return self._visit_hash_call(node)  # type: ignore[attr-defined]
            if node.value == "clone":
                return self._visit_clone_call(node)  # type: ignore[attr-defined]
            if node.value == "reversed":
                return self._visit_reversed_call(node)  # type: ignore[attr-defined]
            spreads = [argument for argument in node.children if argument.type == ASTType.SPREAD_EXPRESSION]
            multi_spread = bool(
                spreads
                and (
                    node.value
                    in {"input", "min", "max", "range", "take", "skip", "transform", "filter", "each", "reduce"}
                    or node.value in {"print", "len", "abs", "iter", "next", "to_list", "Ok", "Err"}
                    and len(node.children) > 1
                )
            )
            if spreads and (
                not multi_spread
                and (
                    node.value not in {"print", "len", "abs", "iter", "next", "to_list", "Ok", "Err"}
                    or len(node.children) != 1
                )
            ):
                self._raise_error("Call spread on builtins is not yet supported", node, code="E0381")
            for argument in node.children:
                if argument.type == ASTType.NAMED_ARGUMENT and node.value != "input":
                    self._raise_error(  # type: ignore[attr-defined]
                        f"'{node.value}' takes no named arguments",
                        argument,
                        code="E0306",
                        help="Pass the values by position",
                    )
            argument_nodes = list(node.children)
            if is_builtin_call and node.value in {"Ok", "Err"} and isinstance(expected_result, ResultType):
                expected_payload = expected_result.success if node.value == "Ok" else expected_result.error
                for spread in spreads:
                    self._declare_wide_literal(spread, TupleType((expected_payload,)))
                arguments = [
                    self._visit_expecting(argument, expected_payload)
                    if self._call_argument_needs_visit(argument, expected_payload)  # type: ignore[attr-defined]
                    else argument
                    for argument in argument_nodes
                ]
            else:
                if node.value == "len" and len(argument_nodes) == 1 and not spreads:
                    # Kept unvisited: a class argument becomes the receiver of its `len` method.
                    len_receiver = deepcopy(argument_nodes[0])
                arguments = []
                for argument in argument_nodes:
                    if argument.type == ASTType.LAMBDA_EXPRESSION:
                        callback = self._stage_callback_type(node, arguments)
                        visited = self._visit_expecting(argument, callback)  # type: ignore[attr-defined]
                    else:
                        visited = self._safe_visit(argument)
                    if not arguments and node.value in _STAGES and argument.type != ASTType.SPREAD_EXPRESSION:
                        visited = self._iterate_source(node, visited)  # type: ignore[attr-defined]
                    arguments.append(visited)
                    if multi_spread and node.value in {"range", "take", "skip"}:
                        builtin_integer_snapshots[id(visited)] = self._constant_integer(visited)
            if any(spread.metadata.get("invalid_spread") for spread in spreads):
                # The number of arguments is unknown, and the spread is already reported.
                self._error_nodes.add(id(node))
                self._record_type(node, UnknownType())
                return node
            if node.value in {"print", "abs", "min", "max"}:
                for spread in spreads:
                    self._validate_destructuring_literals(spread.children[0], spread)  # type: ignore[attr-defined]
            if node.value in {"Ok", "Err"} and expected_result is not None:
                payload = expected_result.success if node.value == "Ok" else expected_result.error
                position = 0
                for argument in arguments:
                    if argument.type == ASTType.SPREAD_EXPRESSION:
                        self._contextualize_spread_literals(argument, (payload,), position)  # type: ignore[attr-defined]
                        position += len(self._call_spread_items(argument))  # type: ignore[attr-defined]
                    else:
                        wrapper = ASTNode(type=ASTType.TUPLE_LITERAL, children=[argument], token=argument.token)
                        spread = ASTNode(type=ASTType.SPREAD_EXPRESSION, children=[wrapper], token=argument.token)
                        self._contextualize_spread_literals(spread, (payload,), position)  # type: ignore[attr-defined]
                        position += 1
            if multi_spread:
                arguments = [
                    item
                    for argument in arguments
                    for item in (
                        self._call_spread_items(argument)  # type: ignore[attr-defined]
                        if argument.type == ASTType.SPREAD_EXPRESSION
                        else [argument]
                    )
                ]
                node.metadata["builtin_spread_arguments"] = arguments
            elif spreads:
                spread = spreads[0]
                spread_type = self._node_type(spread)  # type: ignore[attr-defined]
                if not isinstance(spread_type, TupleType) or len(spread_type.elements) != 1:
                    self._raise_error(  # type: ignore[attr-defined]
                        f"{node.value} spread requires a one-element tuple", spread, TypeMismatchError, code="E0300"
                    )
                spread.metadata["builtin_spread_type"] = spread_type
                if node.value in {"Ok", "Err"}:
                    spread.metadata["result_spread_payload"] = True
                self._record_type(spread, spread_type.elements[0])
            if node.value == "input" and arguments:
                self._raise_error("input expects 0 arguments", node, code="E0306")
        else:
            c_function = getattr(symbol, "c_function", None)
            if c_function is not None:
                self._check_import_call(node, c_function)  # type: ignore[attr-defined]
            if c_function is not None and c_function.variadic:
                signature = self._variadic_call_signature(node, signature)  # type: ignore[attr-defined]
            callbacks = c_function is not None and c_function.callback
            if callbacks:
                for argument in node.children:
                    given = argument.children[0] if argument.type == ASTType.NAMED_ARGUMENT else argument
                    given.metadata["c_callback_argument"] = True
            signature, own = self._call_instance(signature, symbol)  # type: ignore[attr-defined]
            visited = self._c_callback_view(signature) if callbacks else signature  # type: ignore[attr-defined]
            constructor = self._begin_matrix_call(node, symbol)  # type: ignore[attr-defined]
            arguments = self._visit_call_arguments(node, self._explicit_signature(node, visited, own), symbol, own)
            if constructor is not None:
                self._end_matrix_call(node, constructor)  # type: ignore[attr-defined]
            if callbacks:
                self._check_c_callbacks(node, signature)  # type: ignore[attr-defined]
            codegen_name = getattr(symbol, "codegen_name", None) or ""
            if codegen_name == _COMPILE_PATTERN:
                self._check_pattern(node, signature)
            if codegen_name.startswith(FLOAT_MODULES):
                self._check_float_values(node, signature)
        if is_builtin_call and node.value in {"Ok", "Err"} and len(arguments) != 1:
            self._raise_error(f"{node.value} expects one argument", node, code="E0306")
        is_adapter_builtin = node.value in {"take", "skip"} and isinstance(symbol, FunctionSymbol) and symbol.is_builtin
        is_callback_builtin = (
            node.value in {"transform", "filter"} and isinstance(symbol, FunctionSymbol) and symbol.is_builtin
        )
        is_terminal_builtin = node.value == "to_list" and isinstance(symbol, FunctionSymbol) and symbol.is_builtin
        is_reduce_builtin = node.value == "reduce" and isinstance(symbol, FunctionSymbol) and symbol.is_builtin
        is_each_builtin = node.value == "each" and isinstance(symbol, FunctionSymbol) and symbol.is_builtin
        if (
            is_builtin_call
            and node.value in {"print", "min", "max", "abs", "len", "range", "iter", "next"}
            or is_adapter_builtin
            or is_callback_builtin
            or is_terminal_builtin
            or is_reduce_builtin
            or is_each_builtin
        ):
            expected = {
                "print": 1,
                "min": 2,
                "max": 2,
                "abs": 1,
                "len": 1,
                "range": -1,
                "iter": 1,
                "next": 1,
                "take": 2,
                "skip": 2,
                "transform": 2,
                "filter": 2,
                "to_list": 1,
                "reduce": 3,
                "each": 2,
            }[node.value]
            if expected != -1 and len(arguments) != expected:
                self._raise_error(
                    f"{node.value} expects {expected} argument(s), got {len(arguments)}",
                    node,
                    code="E0306",
                    help=f"Provide {expected} arguments",
                )
            if node.value == "range" and len(arguments) not in {1, 2, 3}:
                self._raise_error(
                    f"range expects 1, 2, or 3 arguments, got {len(arguments)}",
                    node,
                    code="E0306",
                    help="Provide one, two, or three arguments",
                )
            for argument in arguments:
                self._require_known(self._node_type(argument))  # type: ignore[attr-defined]
            if node.value == "iter" and not spreads:
                message = "iter requires a variadic tuple, list, set, array, range, or string"
                iterated = self._iterated(arguments[0], message)  # type: ignore[attr-defined]
                if isinstance(self._node_type(iterated), IteratorType):  # type: ignore[attr-defined]
                    # The iterator of an object, or an iterator, which is its own.
                    if iterated is arguments[0]:
                        return self._visit_method_of_call(node, iterated, "iter", visited=True)
                    node.type, node.value, node.children, node.metadata = (
                        iterated.type,
                        iterated.value,
                        iterated.children,
                        iterated.metadata,
                    )
                    self._record_type(node, self._node_type(iterated))  # type: ignore[attr-defined]
                    return node
            if node.value not in {"print", "min", "max", "abs", "len", "range", "next"}:  # The others iterate.
                self._reject_complex_iteration(node, self._node_type(arguments[0]))  # type: ignore[attr-defined]
            if node.value == "range" and len(arguments) == 3:
                step = arguments[2]
                if builtin_integer_snapshots.get(id(step), self._constant_integer(step)) == 0:
                    self._raise_error("range step cannot be zero", step, TypeMismatchError, code="E0380")
            if node.value == "iter":
                if self._iterator_element_type(self._node_type(arguments[0])) is None:
                    self._raise_error(
                        "iter requires a variadic tuple, list, set, array, range, or string",
                        node,
                        TypeMismatchError,
                        code="E0307",
                    )
            if node.value == "next" and not isinstance(self._node_type(arguments[0]), IteratorType):
                self._raise_error("next expects Iterator", node, TypeMismatchError, code="E0307")
            if node.value in {"take", "skip"}:
                source_type = self._node_type(arguments[0])
                if self._iterator_element_type(source_type) is None:
                    self._raise_error(
                        f"{node.value} expects an iterable source as its first argument",
                        node,
                        TypeMismatchError,
                        code="E0307",
                    )
                count = self._node_type(arguments[1])
                if count not in {INT8, INT32, INT64}:
                    self._raise_error(
                        f"{node.value} expects an integer count", arguments[1], TypeMismatchError, code="E0307"
                    )
                literal = builtin_integer_snapshots.get(id(arguments[1]), self._constant_integer(arguments[1]))
                if literal is not None and literal < 0:
                    self._raise_error(
                        f"{node.value} count cannot be negative", arguments[1], TypeMismatchError, code="E0380"
                    )
            if is_callback_builtin:
                source_type = self._node_type(arguments[0])
                callback_type = self._node_type(arguments[1])
                if isinstance(callback_type, FunctionType) and callback_type.effects:
                    self._raise_error(f"{node.value} callback must be effect-set pure", arguments[1], code="E0375")
                source_element = self._iterator_element_type(source_type)
                if source_element is None:
                    self._raise_error(
                        f"{node.value} expects an iterable source as its first argument",
                        node,
                        TypeMismatchError,
                        code="E0307",
                    )
                if not isinstance(callback_type, FunctionType) or len(callback_type.parameters) != 1:
                    self._raise_error(
                        f"{node.value} expects a unary callback", arguments[1], TypeMismatchError, code="E0307"
                    )
                elif callback_type.parameters[0] != source_element:
                    self._raise_error(
                        f"{node.value} callback parameter does not match element type",
                        arguments[1],
                        TypeMismatchError,
                        code="E0307",
                    )
                elif node.value == "transform" and callback_type.returns == NONE:
                    self._raise_error(
                        "transform callback must return a value", arguments[1], TypeMismatchError, code="E0307"
                    )
                if node.value == "filter" and callback_type.returns != BOOL:
                    self._raise_error("filter callback must return bool", arguments[1], TypeMismatchError, code="E0307")
            if is_terminal_builtin and self._iterator_element_type(self._node_type(arguments[0])) is None:
                self._raise_error("to_list expects an iterable source", node, TypeMismatchError, code="E0307")
            if is_reduce_builtin:
                source_element = self._iterator_element_type(self._node_type(arguments[0]))
                seed_type = self._node_type(arguments[1])
                callback_type = self._node_type(arguments[2])
                if source_element is None:
                    self._raise_error("reduce expects an iterable source", node, TypeMismatchError, code="E0307")
                if not isinstance(callback_type, FunctionType) or len(callback_type.parameters) != 2:
                    self._raise_error("reduce expects a binary callback", arguments[2], TypeMismatchError, code="E0307")
                elif callback_type.parameters[0] != seed_type or callback_type.parameters[1] != source_element:
                    self._raise_error(
                        "reduce callback parameters do not match seed and element types",
                        arguments[2],
                        TypeMismatchError,
                        code="E0307",
                    )
                elif callback_type.returns != seed_type:
                    self._raise_error(
                        "reduce callback must return the accumulator type",
                        arguments[2],
                        TypeMismatchError,
                        code="E0307",
                    )
            if is_each_builtin:
                source_element = self._iterator_element_type(self._node_type(arguments[0]))
                callback_type = self._node_type(arguments[1])
                if source_element is None:
                    self._raise_error("each expects an iterable source", node, TypeMismatchError, code="E0307")
                if not isinstance(callback_type, FunctionType) or len(callback_type.parameters) != 1:
                    self._raise_error("each expects a unary callback", arguments[1], TypeMismatchError, code="E0307")
                elif callback_type.parameters[0] != source_element or callback_type.returns != NONE:
                    self._raise_error("each callback must be T -> None", arguments[1], TypeMismatchError, code="E0307")
            if is_reduce_builtin or is_each_builtin:
                callback_type = self._node_type(arguments[-1])
                if isinstance(callback_type, FunctionType):
                    self._check_effects(callback_type.effects, node)
            self._validate_builtin_arguments(node, arguments)
            if node.value == "len" and self._len_method(self._node_type(arguments[0]), node):  # type: ignore[attr-defined]
                if len_receiver is not None:
                    return self._visit_method_of_call(node, len_receiver, "len")
                self._raise_error("len cannot spread a value with a len method", node, code="E0307")  # type: ignore[attr-defined]
        if not (isinstance(symbol, FunctionSymbol) and symbol.is_builtin):
            signature = self._specialize_call(node, signature, symbol, own)
            self._bind_call_arguments(node, signature)
            self._check_contract_call(node, symbol)  # type: ignore[attr-defined]
            if isinstance(symbol, FunctionSymbol) and symbol.native_intrinsic is not None:
                node.metadata["resolved_symbol"] = called_form(symbol, node.metadata.get("bound_argument_defaults", ()))
        self._check_effects(signature.effects, node)
        if is_builtin_call and node.value in {"Ok", "Err"} and arguments and isinstance(expected_result, ResultType):
            # The call around this one infers its type parameters from the payload.
            result_type = without_call_parameters(expected_result)
            assert isinstance(result_type, ResultType)
            expected_payload = result_type.success if node.value == "Ok" else result_type.error
            actual_payload = self._placed_type(arguments[0], expected_payload)  # type: ignore[attr-defined]
            if not self._is_assignable(expected_payload, actual_payload, arguments[0]):
                self._raise_error(
                    f"{node.value} payload {actual_payload} is not assignable to {expected_payload}",
                    arguments[0],
                    TypeMismatchError,
                    code="E0307",
                )
            if is_open(result_type):
                self._open_results.append(node)  # type: ignore[attr-defined]
            if not is_open(expected_payload):
                self._convert_storage(arguments[0], expected_payload)
            elif node.value == "Ok":
                result_type = ResultType(actual_payload, result_type.error)
            else:
                result_type = ResultType(result_type.success, actual_payload)
        elif is_builtin_call and node.value == "Ok" and arguments:
            self._open_results.append(node)  # type: ignore[attr-defined]
            result_type = ResultType(self._node_type(arguments[0]), UnknownType("unknown Result error"))
        elif is_builtin_call and node.value == "Err" and arguments:
            self._open_results.append(node)  # type: ignore[attr-defined]
            result_type = ResultType(UnknownType("unknown Result value"), self._node_type(arguments[0]))
        elif is_builtin_call and node.value in {"abs", "min", "max"} and arguments:
            result_type = self._node_type(arguments[0])
        elif is_builtin_call and node.value == "len":
            result_type = INT64
        elif is_builtin_call and node.value == "range" and arguments:
            # One int64 bound makes an int64 range, so `range(len(values))` works; int32 bounds widen.
            wide = any(self._node_type(argument) == INT64 for argument in arguments)
            result_type = RangeType(INT64 if wide else INT32)
        elif is_builtin_call and node.value == "next" and arguments:
            result_type = ResultType(OptionType(self._node_type(arguments[0]).element), self._pipeline_error())  # type: ignore[attr-defined]
        elif is_builtin_call and (node.value == "iter" or is_adapter_builtin) and arguments:
            result_type = IteratorType(self._iterator_element_type(self._node_type(arguments[0])))
        elif is_callback_builtin and arguments:
            source_type = self._node_type(arguments[0])
            callback_type = self._node_type(arguments[1])
            source_element = self._iterator_element_type(source_type)
            result_type = IteratorType(source_element if node.value == "filter" else callback_type.returns)
        elif is_terminal_builtin and arguments:
            result_type = ResultType(
                CollectionType("list", self._iterator_element_type(self._node_type(arguments[0]))),
                self._pipeline_error(),  # type: ignore[attr-defined]
            )
        elif is_reduce_builtin and arguments:
            result_type = ResultType(self._node_type(arguments[1]), self._pipeline_error())  # type: ignore[attr-defined]
        elif is_each_builtin and arguments:
            result_type = ResultType(NONE, self._pipeline_error())  # type: ignore[attr-defined]
        else:
            result_type = self._decided_result(node, signature)
        self._record_type(node, result_type)
        node.metadata["is_builtin_call"] = is_builtin_call
        return node

    def _len_method(self: Any, semantic_type: SemanticType, node: ASTNode) -> bool:
        """Report whether `len` reads a value through the `len(self) -> int64` method of its class or protocol."""
        if isinstance(semantic_type, TypeParameterType):
            semantic_type = self._type_parameter_bound_type(semantic_type.name)
        base = semantic_type.base if isinstance(semantic_type, GenericType) else semantic_type
        if not isinstance(base, (ClassType, ProtocolType)):
            return False
        symbol = self._type_symbol(base)
        if isinstance(symbol, ClassSymbol):
            method = self._find_method(symbol, "len")
        elif isinstance(symbol, ProtocolSymbol):
            method = symbol.methods.get("len")
        else:
            return False
        if method is None:
            return False
        signature = method.type
        if method.is_static or signature.parameter_names != ("self",) or signature.returns != INT64:
            self._raise_error(
                f"len needs '{base.name}.len' to be a method len(self) -> int64",
                node,
                TypeMismatchError,
                code="E0307",
            )
        return True

    def _visit_method_of_call(
        self: Any,
        node: ASTNode,
        receiver: ASTNode,
        method: str,
        metadata: dict[str, Any] | None = None,
        *,
        arguments: list[ASTNode] | None = None,
        visited: bool = False,
    ) -> ASTNode:
        """Analyze `len(value)` as the call `value.len()`, rewriting the node in place."""
        call = ASTNode(ASTType.CALL_EXPRESSION, method, arguments or [], node.token, metadata or {})
        node.type = ASTType.CLASS_MEMBER_ACCESS
        node.children = [call]
        node.metadata = {}
        if receiver.type == ASTType.IDENTIFIER:
            node.value = receiver.value
        else:
            node.value = f"__{method}_receiver_{node.token.line}_{node.token.column}"
            node.metadata["junction_receiver_expression"] = receiver
            node.metadata["visited_receiver"] = visited
        return self.visit(node)

    def _stage_callback_type(self, node: ASTNode, arguments: list[ASTNode]) -> SemanticType | None:
        """The type a pipeline stage gives a lambda that follows ``arguments``; a transform infers its return type."""
        if (
            node.value not in {"transform", "filter", "reduce", "each"}
            or len(arguments) != (node.value == "reduce") + 1
        ):
            return self._expected_expression_type  # type: ignore[attr-defined]
        types = [self._node_type(argument) for argument in arguments]  # type: ignore[attr-defined]
        # A source that is not iterable is reported by the stage; its lambda is not reported too.
        element = self._iterator_element_type(types[0]) or UnknownType()
        returns = {"filter": BOOL, "each": NONE, "reduce": types[-1]}.get(str(node.value), UnknownType())
        return FunctionType("<lambda>", (*types[1:], element), returns)

    @staticmethod
    def _iterator_element_type(source_type: SemanticType) -> SemanticType | None:
        return iterated_element(source_type)

    def _check_float_values(self, node: ASTNode, signature: FunctionType) -> None:
        """Reject a list[int64] for a function that computes in float64."""
        parameters = signature.parameters[1:] if signature.parameter_names[:1] == ("self",) else signature.parameters
        values = self._call_argument_nodes(node, parameters, signature.parameter_names)  # type: ignore[attr-defined]
        for value, parameter in zip(values, parameters, strict=True):
            kind = self._node_type(value) if value is not None else None  # type: ignore[attr-defined]
            if isinstance(kind, CollectionType) and kind.element == INT64 and kind != parameter:
                self._raise_error(  # type: ignore[attr-defined]
                    f"{node.value} computes in float64, which does not hold every int64",
                    value,
                    TypeMismatchError,
                    code="E0307",
                    help="Convert the list where the numbers are small enough: `let numbers: list[float64] = values`",
                )

    def _decided_result(self, node: ASTNode, signature: FunctionType) -> SemanticType:
        """The type of a call to a function that is not a builtin."""
        codegen_name = str(node.metadata.get("codegen_name"))
        if not codegen_name.startswith(FLOAT_MODULES):
            return signature.returns
        values = self._call_argument_nodes(node, signature.parameters, signature.parameter_names)  # type: ignore[attr-defined]
        kinds = [self._node_type(value) if value is not None else None for value in values]  # type: ignore[attr-defined]
        found = result_member(codegen_name, signature, kinds)
        if found != signature.returns:
            node.metadata["result_member"] = signature.returns, found
        return found

    def _check_pattern(self, node: ASTNode, signature: FunctionType) -> None:
        """Report a mistake in the pattern of `regex.compile` when it is a literal."""
        (pattern,) = self._call_argument_nodes(node, signature.parameters, signature.parameter_names)  # type: ignore[attr-defined]
        if pattern is None or pattern.type != ASTType.STRING_LITERAL:
            return
        try:
            check_pattern(decode_string_value(str(pattern.value)))
        except PatternError as error:
            self._raise_error(  # type: ignore[attr-defined]
                f"Wrong pattern at position {error.position}: {error.message}", pattern, code="E0399"
            )

    def validate_callable_defaults(self) -> None:
        """Reject omitted defaults on callable bindings that are written to.

        The check runs after the module is analyzed so every write to the
        binding is known. It is idempotent: a module graph runs it again
        after every module is analyzed, because a write in another module
        can invalidate a default this module already bound.
        """
        for node, symbol in self._pending_callable_default_checks:
            if id(node) in self._reported_callable_default_checks:
                continue
            if symbol.reassigned:
                self._reported_callable_default_checks.add(id(node))
                self.diagnostics.append(
                    SemanticError(
                        "Omitted defaults on a mutable callable are not supported; provide the argument explicitly",
                        line=node.token.line if node and node.token else None,
                        column=node.token.column if node and node.token else None,
                        code="E0381",
                    )
                )

    def _check_super_pool(self, node: ASTNode) -> None:
        """Validate named values against every constructor in the concrete MRO."""
        current = self._class_stack[-1]
        if any(argument.type != ASTType.NAMED_ARGUMENT for argument in node.children):
            self._raise_error("Multiple-inheritance super requires named arguments", node, code="E0363")
        names: dict[str, SemanticType] = {}
        required: set[str] = set()
        default_effects: dict[str, frozenset[str]] = {}
        for base_name in current.mro[1:]:
            base = current.owner(base_name)
            constructor = base.methods.get("new") if isinstance(base, ClassSymbol) else None
            if constructor is None:
                continue
            self._check_effects(constructor.type.effects, node)
            if constructor.declaration.metadata.get("implicit_constructor"):
                # It passes on the values of the constructors after it, under their own names.
                continue
            declaration = constructor.declaration.value.fn
            parameters = (
                declaration.params[1:]
                if declaration.params and declaration.params[0].name == "self"
                else declaration.params
            )
            expected_types = (
                constructor.type.parameters[1:] if parameters is not declaration.params else constructor.type.parameters
            )
            expected_types = tuple(
                self._substitute_type(expected, self._base_type_bindings(current, base_name))
                for expected in expected_types
            )
            for parameter, expected in zip(parameters, expected_types, strict=True):
                if parameter.name in names:
                    self._raise_error(f"Constructor parameter '{parameter.name}' collides in MRO", node, code="E0378")
                names[parameter.name] = expected
                if parameter.default is None:
                    required.add(parameter.name)
                else:
                    index = declaration.params.index(parameter)
                    if index < len(constructor.type.default_effects):
                        default_effects[parameter.name] = constructor.type.default_effects[index]
        bound: list[ASTNode] = []
        seen: set[str] = set()
        for argument in node.children:
            name = str(argument.value)
            if name not in names:
                self._raise_error(f"Unknown super argument '{name}'", argument, code="E0363")
            if name in seen:
                self._raise_error(f"Argument '{name}' was provided more than once", argument, code="E0363")
            seen.add(name)
            value = self._safe_visit(argument.children[0])
            if not can_assign(names[name], self._node_type(value)):
                self._raise_error(
                    f"Super argument '{name}' type mismatch",
                    value,
                    TypeMismatchError,
                    code="E0307",
                    note=f"Parameter '{name}' is declared as {names[name]}",
                )
            self._convert_storage(value, names[name])
            bound.append(value)
        missing = [name for name in required if name not in seen]
        if missing:
            self._raise_error(
                f"Missing required super argument '{missing[0]}'",
                node,
                code="E0306",
                help=f"Provide argument '{missing[0]}'",
            )
        for name, effects in default_effects.items():
            if name not in seen:
                self._check_effects(effects, node)
        node.metadata["bound_arguments"] = bound
        node.metadata["bound_argument_names"] = tuple(argument.value for argument in node.children)
        node.metadata["bound_argument_types"] = tuple(names[name] for name in node.metadata["bound_argument_names"])
        node.metadata["bound_argument_source_indices"] = list(range(len(node.children)))


__all__ = ["CallableAnalyzerMixin"]
