"""Expression lowering mixin."""

from __future__ import annotations

import ast

from llvmlite import ir

from src.analyzer.symbols import ClassSymbol
from src.analyzer.types import (
    BOOL,
    ArrayType,
    BYTE,
    COMPLEX,
    FLOAT64,
    INT32,
    INT64,
    NONE,
    ClassType,
    CollectionType,
    FunctionType,
    GenericType,
    RecordType,
    MapType,
    OptionType,
    TypeParameterType,
    TupleType,
    UnionType,
)
from src.parser.schema import ASTNode, ASTType


class ExpressionCodegenMixin:
    def _emit_expression(self, node: ASTNode, expected_type: object | None = None) -> ir.Value:
        """Emit LLVM for an expression node."""
        semantic_type = (
            expected_type
            if expected_type is not None
            and (
                node.type
                in {
                    ASTType.NONE_LITERAL,
                    ASTType.ARRAY_LITERAL,
                    ASTType.LIST_LITERAL,
                    ASTType.SET_LITERAL,
                    ASTType.MAP_LITERAL,
                    ASTType.INTEGER_LITERAL,
                    ASTType.BYTE_LITERAL,
                    ASTType.FLOAT_LITERAL,
                    ASTType.BOOLEAN_LITERAL,
                    ASTType.STRING_LITERAL,
                }
                or isinstance(expected_type, (OptionType, UnionType))
            )
            else self._analysis["node_types"].get(id(node))
        )
        if node.type == ASTType.IDENTIFIER and not isinstance(expected_type, (OptionType, UnionType)):
            semantic_type = self._local_semantic_types.get(str(node.value), semantic_type)
        if semantic_type is not None and self._type_substitutions:
            semantic_type = self._substitute_type(semantic_type, self._type_substitutions)
        if expected_type is not None and self._protocol_value_type(expected_type):
            actual_type = self._analysis["node_types"].get(id(node))
            if self._protocol_value_type(actual_type):
                return self._emit_expression(node)
            if actual_type != expected_type:
                return self._emit_protocol_value(node, expected_type)
        llvm_type = self._llvm_type(semantic_type)
        if (
            expected_type is not None
            and node.type == ASTType.CALL_EXPRESSION
            and isinstance(expected_type, (ClassType, GenericType))
        ):
            llvm_type = self._llvm_type(expected_type)
        if (
            isinstance(semantic_type, OptionType)
            and node.type != ASTType.NONE_LITERAL
            and self._analysis["node_types"].get(id(node)) != semantic_type
        ):
            payload = self._emit_expression(node, semantic_type.inner)
            value = self._builder.insert_value(
                ir.Constant(llvm_type, None), ir.Constant(ir.IntType(1), 1), 0, name="option_present"
            )
            return self._builder.insert_value(value, payload, 1, name="option_payload")
        if isinstance(semantic_type, UnionType):
            actual_type = self._analysis["node_types"].get(id(node))
            if actual_type not in semantic_type.members:
                raise self._error("Union literal does not match any member")
            tag = semantic_type.members.index(actual_type)
            if node.type in {ASTType.INTEGER_LITERAL, ASTType.BYTE_LITERAL}:
                payload = ir.Constant(ir.IntType(64), self._integer_literal_value(node))
            else:
                raise self._error("Only integer Union payloads are lowered")
            return ir.Constant(llvm_type, [ir.Constant(ir.IntType(8), tag), payload])
        if node.type in {ASTType.INTEGER_LITERAL, ASTType.BYTE_LITERAL}:
            return ir.Constant(llvm_type, self._integer_literal_value(node))
        if node.type == ASTType.BOOLEAN_LITERAL:
            return ir.Constant(llvm_type, str(node.value).lower() == "true")
        if node.type == ASTType.FLOAT_LITERAL:
            return ir.Constant(llvm_type, float(str(node.value).replace("_", "")))
        if node.type == ASTType.COMPLEX_LITERAL:
            slot = self._builder.alloca(self._complex_type, name="complex_literal")
            value = ir.Constant(self._complex_type, None)
            value = self._builder.insert_value(value, ir.Constant(ir.DoubleType(), 0.0), 0, name="complex_real")
            imaginary = float(str(node.value)[:-1].replace("_", ""))
            value = self._builder.insert_value(value, ir.Constant(ir.DoubleType(), imaginary), 1, name="complex_imag")
            self._builder.store(value, slot)
            return slot
        if node.type == ASTType.STRING_LITERAL:
            return self._emit_string(str(node.value))
        if node.type == ASTType.RECORD_LITERAL:
            return self._emit_record_literal(node, semantic_type)
        if node.type == ASTType.TUPLE_LITERAL:
            if not isinstance(semantic_type, TupleType):
                raise self._error("Tuple literal has no tuple semantic type")
            value = ir.Constant(llvm_type, None)
            for index, (child, child_type) in enumerate(zip(node.children, semantic_type.elements, strict=True)):
                element = self._emit_expression(child, child_type)
                if child.type in {ASTType.IDENTIFIER, ASTType.CLASS_MEMBER_ACCESS, ASTType.ASSIGNMENT_EXPRESSION}:
                    self._retain_managed(element, child_type)
                value = self._builder.insert_value(value, element, index, name=f"tuple_element_{index}")
            return value
        if node.type == ASTType.ARRAY_LITERAL:
            value = ir.Constant(llvm_type, None)
            element_type = semantic_type.element if isinstance(semantic_type, ArrayType) else INT32
            for index, child in enumerate(node.children):
                element = self._emit_expression(child, element_type)
                if child.type in {ASTType.IDENTIFIER, ASTType.CLASS_MEMBER_ACCESS, ASTType.ASSIGNMENT_EXPRESSION}:
                    self._retain_managed(element, element_type)
                value = self._builder.insert_value(value, element, index, name=f"array_element_{index}")
            return value
        if node.type == ASTType.LIST_LITERAL:
            collection_type = semantic_type
            return self._emit_list(
                node, collection_type.element if isinstance(collection_type, CollectionType) else INT32
            )
        if node.type == ASTType.SET_LITERAL:
            return self._emit_set(node, semantic_type.element if isinstance(semantic_type, CollectionType) else INT32)
        if node.type == ASTType.MAP_LITERAL:
            map_type = semantic_type
            if isinstance(map_type, MapType):
                return self._emit_map(node, map_type.key, map_type.value)
            raise self._error("Map literal has no map semantic type")
        if node.type == ASTType.NONE_LITERAL:
            payload_type = llvm_type.elements[1]
            payload = (
                ir.Constant(payload_type, None)
                if isinstance(payload_type, ir.PointerType)
                else ir.Constant(payload_type, 0)
            )
            return ir.Constant(llvm_type, [ir.Constant(ir.IntType(1), 0), payload])
        if node.type == ASTType.IDENTIFIER:
            if str(node.value) in self._default_values:
                return self._default_values[str(node.value)]
            if node.metadata.get("local_function") and node.metadata.get("function_declaration_id") is not None:
                type_arguments = tuple(
                    self._substitute_type(argument, self._type_substitutions)
                    for argument in node.metadata.get("resolved_type_arguments", ())
                )
                slot = self._generic_local_slots.get((node.metadata["function_declaration_id"], type_arguments))
                if slot is not None:
                    return self._builder.load(slot, name=str(node.value))
            slot = self._locals.get(str(node.value))
            if slot is None:
                capture = self._active_captures.get(str(node.value))
                if capture is not None:
                    environment, _, index = capture
                    field_pointer = self._builder.gep(
                        environment, [ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), index)], inbounds=True
                    )
                    return self._builder.load(field_pointer, name=str(node.value))
                recursive = getattr(self, "_recursive_functions", {}).get(str(node.value))
                if recursive is not None:
                    function, environment, signature = recursive
                    value = self._builder.insert_value(
                        ir.Constant(self._callable_value_type(signature), None), function, 0, name="recursive_function"
                    )
                    return self._builder.insert_value(value, environment, 1, name="recursive_closure")
                function_name = str(node.value)
                if node.metadata.get("local_function") and node.metadata.get("function_declaration_id") is not None:
                    function_name = f"{function_name}.local.{node.metadata['function_declaration_id']}"
                resolved_type_arguments = node.metadata.get("resolved_type_arguments")
                if resolved_type_arguments:
                    resolved_type_arguments = tuple(
                        self._substitute_type(argument, self._type_substitutions)
                        for argument in resolved_type_arguments
                    )
                    function_name = self._specialized_function_name(function_name, resolved_type_arguments)
                function = self.module.globals.get(function_name)
                if isinstance(function, ir.Function):
                    signature = semantic_type
                    if not isinstance(signature, FunctionType):
                        raise self._error(f"Function '{node.value}' is missing a signature")
                    callable_type = self._callable_value_type(signature)
                    value = self._builder.insert_value(
                        ir.Constant(callable_type, None), function, 0, name="callable_function"
                    )
                    return self._builder.insert_value(value, self._null_environment(), 1, name="callable")
                raise self._error(f"Cannot lower unresolved identifier '{node.value}'")
            return self._builder.load(slot, name=str(node.value))
        if node.type == ASTType.CALL_EXPRESSION:
            if node.value == "super":
                if not self._current_class:
                    raise self._error("Cannot lower super outside a class")
                current_symbol = self._analysis["symbols"][self._current_class]
                if len(current_symbol.mro) < 2:
                    raise self._error("Cannot lower super without a parent class")
                receiver = self._builder.load(self._locals["self"], name="self")
                owner_index = self._constructor_owner_index
                if owner_index is None:
                    owner_index = 0
                next_index = owner_index + 1
                if next_index >= len(current_symbol.mro):
                    return receiver
                names = node.metadata.get("bound_argument_names", ())
                values = dict(zip(names, node.metadata.get("bound_arguments", ()), strict=False))
                values = {**self._constructor_values, **values}
                self._emit_constructor_chain(self._current_class, next_index, values)
                return receiver
            if node.value in {"Ok", "Err"}:
                payload = self._emit_expression(node.children[0])
                return ir.Constant(llvm_type, [ir.Constant(ir.IntType(1), 1 if node.value == "Ok" else 0), payload])
            if node.value == "print":
                return self._emit_builtin_print(node)
            if node.value == "input":
                return self._emit_builtin_input()
            if node.value == "range":
                return self._emit_builtin_range(node)
            if node.value == "len":
                return self._emit_builtin_len(node, llvm_type)
            if node.value == "abs":
                return self._emit_builtin_abs(node)
            if node.value == "min":
                return self._emit_builtin_minmax(node, take_min=True)
            if node.value == "max":
                return self._emit_builtin_minmax(node, take_min=False)
            constructor_name = str(node.value)
            resolved_type_arguments = node.metadata.get("resolved_type_arguments")
            if resolved_type_arguments:
                constructor_name = self._specialized_class_name(constructor_name, tuple(resolved_type_arguments))
            if constructor_name in self._class_types:
                constructor = self.module.globals.get(f"{constructor_name}.new")
                if isinstance(constructor, ir.Function):
                    arguments, temporaries = self._emit_call_arguments(
                        node.children,
                        node.metadata.get("bound_arguments"),
                        node.metadata.get("bound_argument_names"),
                        node.metadata.get("bound_argument_defaults"),
                        argument_types=node.metadata.get("bound_argument_types"),
                        source_indices=node.metadata.get("bound_argument_source_indices"),
                    )
                    result = self._builder.call(constructor, arguments, name="constructor_call")
                    self._release_call_temporaries(temporaries)
                    if (
                        result.type != llvm_type
                        and isinstance(result.type, ir.PointerType)
                        and isinstance(llvm_type, ir.PointerType)
                    ):
                        result = self._builder.bitcast(result, llvm_type, name="base_constructor_result")
                    return result
                if node.children:
                    raise self._error(f"Class '{node.value}' has no constructor accepting arguments")
                substitutions = {}
                if isinstance(semantic_type, GenericType):
                    symbol = self._analysis["symbols"].get(semantic_type.base.name)
                    substitutions = dict(
                        zip(getattr(symbol, "type_parameters", ()), semantic_type.arguments, strict=True)
                    )
                result = self._emit_empty_class_instance(
                    constructor_name, self._llvm_type(semantic_type), substitutions
                )
                if (
                    result.type != llvm_type
                    and isinstance(result.type, ir.PointerType)
                    and isinstance(llvm_type, ir.PointerType)
                ):
                    result = self._builder.bitcast(result, llvm_type, name="base_constructor_result")
                return result
            function_name = str(node.value)
            if node.metadata.get("local_function") and node.metadata.get("function_declaration_id") is not None:
                function_name = f"{function_name}.local.{node.metadata['function_declaration_id']}"
            resolved_type_arguments = node.metadata.get("resolved_type_arguments")
            if resolved_type_arguments:
                resolved_type_arguments = tuple(
                    self._substitute_type(argument, self._type_substitutions) for argument in resolved_type_arguments
                )
                function_name = self._specialized_function_name(function_name, resolved_type_arguments)
            function = self.module.globals.get(function_name)
            arguments, temporaries = self._emit_call_arguments(
                node.children,
                node.metadata.get("bound_arguments"),
                node.metadata.get("bound_argument_names"),
                node.metadata.get("bound_argument_defaults"),
                argument_types=node.metadata.get("bound_argument_types"),
                source_indices=node.metadata.get("bound_argument_source_indices"),
            )
            if node.metadata.get("local_function") and node.metadata.get("function_declaration_id") is not None:
                type_arguments = tuple(
                    self._substitute_type(argument, self._type_substitutions)
                    for argument in node.metadata.get("resolved_type_arguments", ())
                )
                slot = self._generic_local_slots.get((node.metadata["function_declaration_id"], type_arguments))
                if slot is not None:
                    closure = self._builder.load(slot, name="generic_local_closure")
                    function_pointer = self._builder.extract_value(closure, 0, name="closure_function")
                    environment = self._builder.extract_value(closure, 1, name="closure_environment")
                    result = self._builder.call(function_pointer, [environment, *arguments], name="closure_call")
                    self._release_call_temporaries(temporaries)
                    return result
            recursive = getattr(self, "_recursive_functions", {}).get(str(node.value))
            if recursive is not None:
                function, environment, _ = recursive
                result = self._builder.call(function, [environment, *arguments], name="recursive_call")
                self._release_call_temporaries(temporaries)
                return result
            if isinstance(function, ir.Function):
                result = self._builder.call(function, [self._null_environment(), *arguments], name="call")
                self._release_call_temporaries(temporaries)
                return result
            slot = self._locals.get(str(node.value))
            if slot is not None:
                closure = self._builder.load(slot, name="closure")
                function_pointer = self._builder.extract_value(closure, 0, name="closure_function")
                environment = self._builder.extract_value(closure, 1, name="closure_environment")
                result = self._builder.call(function_pointer, [environment, *arguments], name="closure_call")
                self._release_call_temporaries(temporaries)
                return result
            capture = self._active_captures.get(str(node.value))
            if capture is not None:
                environment, _, index = capture
                field_pointer = self._builder.gep(
                    environment, [ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), index)], inbounds=True
                )
                closure = self._builder.load(field_pointer, name="closure")
                function_pointer = self._builder.extract_value(closure, 0, name="closure_function")
                environment = self._builder.extract_value(closure, 1, name="closure_environment")
                result = self._builder.call(function_pointer, [environment, *arguments], name="closure_call")
                self._release_call_temporaries(temporaries)
                return result
            raise self._error(f"Cannot lower unresolved function '{node.value}'")
        if node.type == ASTType.LAMBDA_EXPRESSION:
            return self._emit_lambda(node)
        if node.type == ASTType.CLASS_MEMBER_ACCESS:
            return self._emit_member_access(node)
        if node.type == ASTType.ASSIGNMENT_EXPRESSION:
            return self._emit_assignment(node)
        if node.type == ASTType.LOGICAL_EXPRESSION:
            left = self._emit_expression(node.children[0])
            right = self._emit_expression(node.children[1])
            operator = node.value.value if hasattr(node.value, "value") else str(node.value)
            if operator == "and":
                return self._builder.and_(left, right, name="logical_and")
            if operator == "or":
                return self._builder.or_(left, right, name="logical_or")
            comparisons = {"==": "==", "!=": "!=", "<": "<", "<=": "<=", ">": ">", ">=": ">="}
            predicate = comparisons.get(operator)
            if predicate is None:
                raise self._error(f"Unsupported logical operator '{operator}'")
            left_semantic_type = self._analysis["node_types"].get(id(node.children[0]))
            right_semantic_type = self._analysis["node_types"].get(id(node.children[1]))
            if operator in {"==", "!="} and (left_semantic_type == COMPLEX or right_semantic_type == COMPLEX):
                if not self._is_complex_value(left):
                    left = self._promote_to_complex(left, node.children[0])
                if not self._is_complex_value(right):
                    right = self._promote_to_complex(right, node.children[1])
            if isinstance(left.type, ir.FloatType):
                return self._builder.fcmp_ordered(predicate, left, right, name="comparison")
            if operator in {"==", "!="}:
                record_type = self._analysis["node_types"].get(id(node.children[0]))
                if isinstance(record_type, RecordType) or (
                    isinstance(record_type, GenericType) and isinstance(record_type.base, RecordType)
                ):
                    left_slot = self._builder.alloca(left.type, name="record_left")
                    right_slot = self._builder.alloca(right.type, name="record_right")
                    self._builder.store(left, left_slot)
                    self._builder.store(right, right_slot)
                    descriptor = self._type_ops_descriptor(record_type)
                    equal = self._builder.load(
                        self._builder.gep(descriptor, [ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), 7)])
                    )
                    equal_type = ir.FunctionType(
                        ir.IntType(1), (ir.IntType(8).as_pointer(), ir.IntType(8).as_pointer())
                    )
                    result = self._builder.call(
                        self._builder.bitcast(equal, equal_type.as_pointer()),
                        (self._void_pointer(left_slot), self._void_pointer(right_slot)),
                        name="record_equal",
                    )
                    return (
                        self._builder.xor(result, ir.Constant(ir.IntType(1), 1), name="record_not_equal")
                        if operator == "!="
                        else result
                    )
            if operator in {"==", "!="} and self._is_complex_value(left) and self._is_complex_value(right):
                return self._emit_complex_compare(operator, left, right)
            left_type = self._analysis["node_types"].get(id(node.children[0]))
            right_type = self._analysis["node_types"].get(id(node.children[1]))
            if left_type == BYTE and right_type == BYTE:
                return self._builder.icmp_unsigned(predicate, left, right, name="comparison")
            return self._builder.icmp_signed(predicate, left, right, name="comparison")
        if node.type == ASTType.BINARY_EXPRESSION:
            left = self._emit_expression(node.children[0])
            right = self._emit_expression(node.children[1])
            operator = (
                str(node.value[1])
                if isinstance(node.value, list) and len(node.value) == 3
                else (node.value.value if hasattr(node.value, "value") else str(node.value))
            )
            complex_operands = {
                self._analysis["node_types"].get(id(node.children[0])),
                self._analysis["node_types"].get(id(node.children[1])),
            }
            if self._analysis["node_types"].get(id(node)) == COMPLEX or COMPLEX in complex_operands:
                if not self._is_complex_value(left):
                    left = self._promote_to_complex(left, node.children[0])
                if not self._is_complex_value(right):
                    right = self._promote_to_complex(right, node.children[1])
            if operator in {"==", "!="} and self._is_complex_value(left) and self._is_complex_value(right):
                return self._emit_complex_compare(operator, left, right)
            if isinstance(llvm_type, ir.IntType):
                left = self._promote_integer_operand(left, node.children[0], llvm_type)
                right = self._promote_integer_operand(right, node.children[1], llvm_type)
            operations = {
                "+": self._builder.add,
                "-": self._builder.sub,
                "*": self._builder.mul,
                "&": self._builder.and_,
                "|": self._builder.or_,
                "^": self._builder.xor,
                "<<": self._builder.shl,
                ">>": self._builder.lshr,
            }
            if operator == "//":
                self._guard_nonzero(right)
                return self._builder.sdiv(left, right, name="value")
            if operator == "%":
                self._guard_nonzero(right)
                return self._builder.srem(left, right, name="value")
            if isinstance(llvm_type, (ir.FloatType, ir.DoubleType)) and operator == "/":
                left = self._promote_float_operand(left, node.children[0], llvm_type)
                right = self._promote_float_operand(right, node.children[1], llvm_type)
                return self._builder.fdiv(left, right, name="value")
            if isinstance(llvm_type, ir.IntType) and operator in {"<<", ">>"}:
                shift_width = (
                    32
                    if BYTE
                    in {
                        self._analysis["node_types"].get(id(node.children[0])),
                        self._analysis["node_types"].get(id(node.children[1])),
                    }
                    else llvm_type.width
                )
                self._guard_shift_count(right, shift_width)
                return operations[operator](left, right, name="value")
            if isinstance(llvm_type, ir.IntType) and operator == "**":
                return self._emit_integer_power(left, right)
            if isinstance(llvm_type, ir.IntType) and operator in {"+", "-", "*"}:
                return self._checked_integer_operation(operator, left, right)
            if isinstance(llvm_type, ir.IntType) and operator in {"&", "|", "^"}:
                return operations[operator](left, right, name="value")
            if self._is_complex_value(left) and self._is_complex_value(right):
                return self._emit_complex_binary(operator, left, right)
            operation = operations.get(operator)
            if operation is None:
                raise self._error(f"Unsupported integer operator '{operator}'")
            return operation(left, right, name="value")
        if node.type == ASTType.CAST_EXPRESSION:
            return self._emit_cast_expression(node)
        raise self._error(f"Unsupported main expression: {node.type.value}")

    @staticmethod
    def _integer_literal_value(node: ASTNode) -> int:
        if node.type == ASTType.BYTE_LITERAL:
            decoded = ast.literal_eval(f"b'{node.value}'")
            if not isinstance(decoded, bytes) or len(decoded) != 1:
                raise ValueError("byte literal must decode to exactly one byte")
            return decoded[0]
        return int(str(node.value).replace("_", ""), 0)

    def _promote_integer_operand(self, value: ir.Value, node: ASTNode, target: ir.IntType) -> ir.Value:
        if not isinstance(value.type, ir.IntType) or value.type.width >= target.width:
            return value
        source_type = self._analysis["node_types"].get(id(node))
        extension = "zext" if source_type == BYTE else "sext"
        return getattr(self._builder, extension)(value, target, name="promoted_integer")

    def _promote_float_operand(self, value: ir.Value, node: ASTNode, target: ir.Type) -> ir.Value:
        if isinstance(value.type, ir.IntType):
            source_type = self._analysis["node_types"].get(id(node))
            conversion = "uitofp" if source_type == BYTE else "sitofp"
            return getattr(self._builder, conversion)(value, target, name="promoted_float")
        if isinstance(value.type, ir.FloatType) and isinstance(target, ir.DoubleType):
            return self._builder.fpext(value, target, name="promoted_float")
        return value

    def _promote_to_complex(self, value: ir.Value, node: ASTNode) -> ir.Value:
        component = self._promote_float_operand(value, node, ir.DoubleType())
        complex_type = self._complex_type
        result = ir.Constant(complex_type, None)
        result = self._builder.insert_value(result, component, 0, name="complex_real")
        result = self._builder.insert_value(result, ir.Constant(ir.DoubleType(), 0.0), 1, name="complex_imag")
        slot = self._builder.alloca(complex_type, name="complex_promoted")
        self._builder.store(result, slot)
        return slot

    def _emit_empty_class_instance(
        self, class_name: str, llvm_type: ir.Type, substitutions: dict[str, object] | None = None
    ) -> ir.Value:
        """Allocate and initialize an empty class instance."""
        malloc_type = ir.FunctionType(ir.IntType(8).as_pointer(), (ir.IntType(64),))
        malloc = self.module.globals.get("malloc") or ir.Function(self.module, malloc_type, name="malloc")
        class_size = self._builder.ptrtoint(
            self._builder.gep(ir.Constant(llvm_type, None), [ir.Constant(ir.IntType(32), 1)]), ir.IntType(64)
        )
        raw = self._builder.call(malloc, (class_size,), name="class_alloc")
        instance = self._builder.bitcast(raw, llvm_type, name="class")
        refcount = self._builder.gep(
            instance, [ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), 0)], inbounds=True
        )
        self._builder.store(ir.Constant(ir.IntType(64), 1), refcount)
        vtable_pointer = self._builder.gep(
            instance, [ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), 1)], inbounds=True
        )
        self._builder.store(self._vtable_globals[class_name], vtable_pointer)
        previous_substitutions = self._type_substitutions
        self._type_substitutions = substitutions or {}
        try:
            for field_name, field_type in self._class_field_types[class_name].items():
                default = self._class_defaults.get(class_name, {}).get(field_name)
                if default is None and not isinstance(field_type, OptionType):
                    raise self._error(f"Class '{class_name}' has required field '{field_name}' but no constructor")
                field_pointer = self._builder.gep(
                    instance,
                    [
                        ir.Constant(ir.IntType(32), 0),
                        ir.Constant(ir.IntType(32), self._class_fields[class_name][field_name] + 2),
                    ],
                    inbounds=True,
                )
                default_node = default or ASTNode(type=ASTType.NONE_LITERAL, value=None, token=None)
                self._builder.store(self._emit_expression(default_node, field_type), field_pointer)
        finally:
            self._type_substitutions = previous_substitutions
        return instance

    def _emit_member_access(
        self, node: ASTNode, receiver_override=None, receiver_type_override=None, receiver_slot_override=None
    ) -> ir.Value:
        """Emit LLVM for member access and method dispatch."""
        receiver_name = "self" if node.value == "super" else str(node.value)
        member = node.children[0]
        class_symbol = self._analysis["symbols"].get(receiver_name)
        if isinstance(class_symbol, ClassSymbol) and member.type == ASTType.CALL_EXPRESSION:
            method = class_symbol.methods.get(str(member.value))
            owner_name = class_symbol.name
            for base_name in class_symbol.mro[1:] if class_symbol.mro else class_symbol.bases:
                base = self._analysis["symbols"].get(base_name)
                if method is None and isinstance(base, ClassSymbol) and str(member.value) in base.methods:
                    method = base.methods[str(member.value)]
                    owner_name = base_name
            if method is not None and method.is_static:
                owner = self._method_owner(owner_name, str(member.value))
                method_arguments = tuple(member.metadata.get("resolved_type_arguments", ()))
                suffix = self._specialized_function_suffix(method_arguments) if method_arguments else None
                function_name = f"{owner}.{member.value}.{suffix}" if suffix else f"{owner}.{member.value}"
                function = self.module.globals.get(function_name) if owner else None
                if not isinstance(function, ir.Function):
                    raise self._error(f"Cannot lower unresolved static method '{member.value}'")
                arguments, temporaries = self._emit_call_arguments(
                    member.children,
                    member.metadata.get("bound_arguments"),
                    member.metadata.get("bound_argument_names"),
                    member.metadata.get("bound_argument_defaults"),
                    argument_types=member.metadata.get("bound_argument_types"),
                    source_indices=member.metadata.get("bound_argument_source_indices"),
                )
                result = self._builder.call(function, arguments, name="static_call")
                self._release_call_temporaries(temporaries)
                return result
        slot = self._locals.get(receiver_name)
        receiver_type = receiver_type_override or self._local_semantic_types.get(receiver_name)
        if receiver_type is not None and self._type_substitutions:
            receiver_type = self._substitute_type(receiver_type, self._type_substitutions)
        active_capture = self._active_captures.get(receiver_name)
        if receiver_override is not None:
            receiver = receiver_override
        else:
            if slot is None and active_capture is not None:
                receiver_type = active_capture[1]
            if slot is None and receiver_name in self._default_values:
                receiver = self._default_values[receiver_name]
                receiver_type = self._default_types.get(receiver_name)
            elif slot is not None:
                receiver = self._builder.load(slot, name=str(node.value))
            elif receiver_name in self._active_captures:
                environment, _, index = active_capture
                field_pointer = self._builder.gep(
                    environment, [ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), index)], inbounds=True
                )
                receiver = self._builder.load(field_pointer, name=str(node.value))
            else:
                raise self._error(f"Cannot lower unresolved class receiver '{node.value}'")
        if self._protocol_value_type(receiver_type):
            protocol_name = self._protocol_global_name(receiver_type)
            protocol = self._analysis["symbols"][protocol_name]
            data = self._builder.extract_value(receiver, 0, name="protocol_data")
            witness = self._builder.extract_value(receiver, 1, name="protocol_witness")
            if member.type != ASTType.CALL_EXPRESSION:
                field = protocol.attributes.get(str(member.value))
                if field is None:
                    raise self._error(f"Unknown protocol field '{member.value}'")
                bindings = (
                    dict(zip(protocol.type_parameters, receiver_type.arguments, strict=True))
                    if isinstance(receiver_type, GenericType)
                    else {}
                )
                if isinstance(receiver_type, GenericType):
                    bindings.update(dict(receiver_type.associated_bindings))
                field_type = self._substitute_type(field.type, bindings)
                slot = self._protocol_slots[protocol_name][f"{member.value}.read"]
                slot_pointer = self._builder.gep(
                    witness, [ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), slot)]
                )
                pointer = self._builder.load(slot_pointer, name="protocol_field_read")
                function_type = ir.FunctionType(self._llvm_type(field_type), (ir.IntType(8).as_pointer(),))
                callee = self._builder.bitcast(pointer, function_type.as_pointer(), name="protocol_field_reader")
                field_value = self._builder.call(callee, (data,), name="protocol_field_read")
                if member.type == ASTType.CLASS_MEMBER_ACCESS and member.children:
                    return self._emit_member_access(member, field_value, field_type)
                return field_value
            method = protocol.methods.get(str(member.value))
            if method is None:
                raise self._error(f"Unknown protocol method '{member.value}'")
            bindings = (
                dict(zip(protocol.type_parameters, receiver_type.arguments, strict=True))
                if isinstance(receiver_type, GenericType)
                else {}
            )
            if isinstance(receiver_type, GenericType):
                bindings.update(dict(receiver_type.associated_bindings))
            signature = self._substitute_type(method.type, bindings)
            if not signature.parameters or not isinstance(signature.parameters[0], TypeParameterType):
                raise self._error(f"Protocol method '{protocol_name}.{member.value}' must declare Self")
            argument_types = tuple(
                receiver_type if isinstance(parameter, TypeParameterType) else parameter
                for parameter in signature.parameters[1:]
            )
            arguments, temporaries = self._emit_call_arguments(
                member.children,
                member.metadata.get("bound_arguments"),
                member.metadata.get("bound_argument_names"),
                member.metadata.get("bound_argument_defaults"),
                argument_types=argument_types,
                source_indices=member.metadata.get("bound_argument_source_indices"),
            )
            slot = self._protocol_slots[protocol_name][str(member.value)]
            slot_pointer = self._builder.gep(
                witness, [ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), slot)]
            )
            pointer = self._builder.load(slot_pointer, name="protocol_method_pointer")
            return_type = signature.returns
            if isinstance(signature.returns, TypeParameterType):
                return_type = receiver_type
            elif isinstance(signature.returns, OptionType) and isinstance(signature.returns.inner, TypeParameterType):
                return_type = OptionType(receiver_type)
            function_type = ir.FunctionType(
                self._protocol_return_llvm_type(signature.returns, protocol.type)
                if isinstance(signature.returns, (TypeParameterType, OptionType))
                else self._llvm_type(return_type),
                [ir.IntType(8).as_pointer(), *[self._llvm_type(parameter) for parameter in argument_types]],
            )
            callee = self._builder.bitcast(pointer, function_type.as_pointer(), name="protocol_method")
            result = self._builder.call(callee, [data, *arguments], name="protocol_call")
            self._release_call_temporaries(temporaries)
            return result
        if isinstance(receiver_type, ArrayType) and member.type == ASTType.CALL_EXPRESSION:
            call_arguments = member.metadata.get("bound_arguments", member.children)
            if member.value == "contains":
                needle = self._emit_expression(call_arguments[0], receiver_type.element)
                found = ir.Constant(ir.IntType(1), 0)
                for index in range(receiver_type.length):
                    element = self._builder.extract_value(receiver, index, name="array_contains_element")
                    if isinstance(element.type, (ir.FloatType, ir.DoubleType)):
                        match = self._builder.fcmp_ordered("==", element, needle, name="array_contains_match")
                    elif isinstance(element.type, (ir.IntType, ir.PointerType)):
                        match = self._builder.icmp_signed("==", element, needle, name="array_contains_match")
                    else:
                        raise self._error(f"array.contains does not support element type {receiver_type.element}")
                    found = self._builder.or_(found, match, name="array_contains_result")
                return found
            if member.value == "len":
                if call_arguments:
                    raise self._error("array.len expects no arguments")
                return ir.Constant(ir.IntType(64), receiver_type.length)
            if member.value == "get":
                array_slot = self._builder.alloca(self._llvm_type(receiver_type), name="array_get_value")
                self._builder.store(receiver, array_slot)
                index = self._emit_expression(call_arguments[0], INT64)
                is_negative = self._builder.icmp_signed(
                    "<", index, ir.Constant(ir.IntType(64), 0), name="array_index_negative"
                )
                is_too_large = self._builder.icmp_signed(
                    ">=", index, ir.Constant(ir.IntType(64), receiver_type.length), name="array_index_too_large"
                )
                out_of_bounds = self._builder.or_(is_negative, is_too_large, name="array_index_out_of_bounds")
                trap_block = self._builder.function.append_basic_block("array_get_trap")
                continue_block = self._builder.function.append_basic_block("array_get_continue")
                self._builder.cbranch(out_of_bounds, trap_block, continue_block)
                trap_builder = ir.IRBuilder(trap_block)
                trap = self.module.globals.get("llvm.trap") or ir.Function(
                    self.module, ir.FunctionType(ir.VoidType(), ()), name="llvm.trap"
                )
                trap_builder.call(trap, ())
                trap_builder.unreachable()
                self._builder.position_at_end(continue_block)
                element_ptr = self._builder.gep(
                    array_slot, [ir.Constant(ir.IntType(64), 0), index], inbounds=True, name="array_element_ptr"
                )
                element = self._builder.load(element_ptr, name="array_element")
                self._retain_managed(element, receiver_type.element)
                return element
            if member.value == "set":
                array_slot = receiver_slot_override or self._locals.get(str(node.value))
                if array_slot is None:
                    raise self._error("array.set requires a local array receiver")
                index = self._emit_expression(call_arguments[0], INT64)
                value = self._emit_expression(call_arguments[1], receiver_type.element)
                is_negative = self._builder.icmp_signed(
                    "<", index, ir.Constant(ir.IntType(64), 0), name="array_index_negative"
                )
                is_too_large = self._builder.icmp_signed(
                    ">=", index, ir.Constant(ir.IntType(64), receiver_type.length), name="array_index_too_large"
                )
                out_of_bounds = self._builder.or_(is_negative, is_too_large, name="array_index_out_of_bounds")
                trap_block = self._builder.function.append_basic_block("array_set_trap")
                continue_block = self._builder.function.append_basic_block("array_set_continue")
                self._builder.cbranch(out_of_bounds, trap_block, continue_block)
                trap_builder = ir.IRBuilder(trap_block)
                trap = self.module.globals.get("llvm.trap") or ir.Function(
                    self.module, ir.FunctionType(ir.VoidType(), ()), name="llvm.trap"
                )
                trap_builder.call(trap, ())
                trap_builder.unreachable()
                self._builder.position_at_end(continue_block)
                element_ptr = self._builder.gep(
                    array_slot, [ir.Constant(ir.IntType(64), 0), index], inbounds=True, name="array_element_ptr"
                )
                self._retain_managed(value, receiver_type.element)
                self._release_managed(
                    self._builder.load(element_ptr, name="array_element_to_replace"), receiver_type.element
                )
                self._builder.store(value, element_ptr)
                if call_arguments[1].type not in {ASTType.IDENTIFIER, ASTType.CLASS_MEMBER_ACCESS}:
                    self._release_managed(value, receiver_type.element)
                return ir.Constant(ir.IntType(1), 0)
        if isinstance(receiver_type, CollectionType) and member.type == ASTType.CALL_EXPRESSION:
            call_arguments = member.metadata.get("bound_arguments", member.children)
            if receiver_type.name.startswith("list[") and member.value == "append":
                element_type = self._collection_element_llvm_type(receiver_type.element)
                runtime_type = ir.FunctionType(ir.IntType(8), (ir.IntType(8).as_pointer(), ir.IntType(8).as_pointer()))
                runtime = self.module.globals.get("sigil_list_append") or ir.Function(
                    self.module, runtime_type, name="sigil_list_append"
                )
                value = self._emit_expression(call_arguments[0], receiver_type.element)
                if receiver_type.element == BOOL:
                    value = self._builder.zext(value, element_type, name="bool_value")
                value_slot = self._builder.alloca(element_type, name="list_append_value")
                self._builder.store(value, value_slot)
                success = self._builder.call(runtime, (receiver, self._void_pointer(value_slot)))
                self._trap_on_runtime_failure(success, "list_append")
                if call_arguments[0].type not in {
                    ASTType.IDENTIFIER,
                    ASTType.CLASS_MEMBER_ACCESS,
                    ASTType.ASSIGNMENT_EXPRESSION,
                }:
                    self._release_managed(value, receiver_type.element)
                return ir.Constant(ir.IntType(1), 0)
            if receiver_type.name.startswith("list[") and member.value == "len":
                runtime_type = ir.FunctionType(ir.IntType(64), (ir.IntType(8).as_pointer(),))
                runtime = self.module.globals.get("sigil_list_len") or ir.Function(
                    self.module, runtime_type, name="sigil_list_len"
                )
                return self._builder.call(runtime, (receiver,), name="length")
            if receiver_type.name.startswith("list[") and member.value == "get":
                element_type = self._collection_element_llvm_type(receiver_type.element)
                runtime_type = ir.FunctionType(
                    ir.IntType(8), (ir.IntType(8).as_pointer(), ir.IntType(64), ir.IntType(8).as_pointer())
                )
                runtime = self.module.globals.get("sigil_list_get") or ir.Function(
                    self.module, runtime_type, name="sigil_list_get"
                )
                index = self._emit_expression(call_arguments[0], INT64)
                if index.type.width != 64:
                    index = self._builder.sext(index, ir.IntType(64), name="index")
                value_slot = self._builder.alloca(element_type, name="list_get_value")
                found = self._builder.call(
                    runtime, (receiver, index, self._void_pointer(value_slot)), name="list_get_found"
                )
                found = self._builder.icmp_unsigned("!=", found, ir.Constant(ir.IntType(8), 0), name="list_get_ok")
                trap_block = self._builder.function.append_basic_block("list_get_trap")
                continue_block = self._builder.function.append_basic_block("list_get_continue")
                self._builder.cbranch(found, continue_block, trap_block)
                self._builder.position_at_end(trap_block)
                trap = self.module.globals.get("llvm.trap") or ir.Function(
                    self.module, ir.FunctionType(ir.VoidType(), ()), name="llvm.trap"
                )
                self._builder.call(trap, ())
                self._builder.unreachable()
                self._builder.position_at_end(continue_block)
                value = self._builder.load(value_slot, name="element")
                if receiver_type.element == BOOL:
                    value = self._builder.trunc(value, ir.IntType(1), name="bool_element")
                return value
        if isinstance(receiver_type, MapType) and member.type == ASTType.CALL_EXPRESSION:
            call_arguments = member.metadata.get("bound_arguments", member.children)
            key_type, value_type = receiver_type.key, receiver_type.value
            key_llvm_type = self._collection_element_llvm_type(key_type)
            value_llvm_type = self._collection_element_llvm_type(value_type)
            if member.value == "get":
                runtime_type = ir.FunctionType(
                    ir.IntType(8),
                    (ir.IntType(8).as_pointer(), ir.IntType(8).as_pointer(), ir.IntType(8).as_pointer()),
                )
                runtime_name = "sigil_map_get"
                runtime = self.module.globals.get(runtime_name) or ir.Function(
                    self.module, runtime_type, name=runtime_name
                )
                key = self._emit_expression(call_arguments[0], key_type)
                fallback = self._emit_expression(call_arguments[1], value_type)
                if key_type == BOOL:
                    key = self._builder.zext(key, key_llvm_type, name="bool_key")
                if value_type == BOOL:
                    fallback = self._builder.zext(fallback, value_llvm_type, name="bool_fallback")
                key_slot = self._builder.alloca(key_llvm_type, name="map_get_key")
                value_slot = self._builder.alloca(value_llvm_type, name="map_get_value")
                self._builder.store(key, key_slot)
                if call_arguments[1].type in {
                    ASTType.IDENTIFIER,
                    ASTType.CLASS_MEMBER_ACCESS,
                    ASTType.ASSIGNMENT_EXPRESSION,
                }:
                    self._retain_managed(fallback, value_type)
                self._builder.store(fallback, value_slot)
                self._builder.call(runtime, (receiver, self._void_pointer(key_slot), self._void_pointer(value_slot)))
                value = self._builder.load(value_slot, name="map_value")
                return self._builder.trunc(value, ir.IntType(1), name="bool_map_value") if value_type == BOOL else value
            if member.value == "set":
                runtime_type = ir.FunctionType(
                    ir.IntType(8),
                    (ir.IntType(8).as_pointer(), ir.IntType(8).as_pointer(), ir.IntType(8).as_pointer()),
                )
                runtime_name = "sigil_map_set"
                runtime = self.module.globals.get(runtime_name) or ir.Function(
                    self.module, runtime_type, name=runtime_name
                )
                key = self._emit_expression(call_arguments[0], key_type)
                value = self._emit_expression(call_arguments[1], value_type)
                if key_type == BOOL:
                    key = self._builder.zext(key, key_llvm_type, name="bool_key")
                if value_type == BOOL:
                    value = self._builder.zext(value, value_llvm_type, name="bool_value")
                key_slot = self._builder.alloca(key_llvm_type, name="map_set_key")
                value_slot = self._builder.alloca(value_llvm_type, name="map_set_value")
                self._builder.store(key, key_slot)
                self._builder.store(value, value_slot)
                success = self._builder.call(
                    runtime, (receiver, self._void_pointer(key_slot), self._void_pointer(value_slot))
                )
                self._trap_on_runtime_failure(success, "map_set")
                if call_arguments[0].type not in {
                    ASTType.IDENTIFIER,
                    ASTType.CLASS_MEMBER_ACCESS,
                    ASTType.ASSIGNMENT_EXPRESSION,
                }:
                    self._release_managed(key, key_type)
                if call_arguments[1].type not in {
                    ASTType.IDENTIFIER,
                    ASTType.CLASS_MEMBER_ACCESS,
                    ASTType.ASSIGNMENT_EXPRESSION,
                }:
                    self._release_managed(value, value_type)
                return ir.Constant(ir.IntType(1), 0)
            raise self._error(f"Unknown map member '{member.value}'")

        if isinstance(receiver_type, (RecordType, GenericType)) and (
            isinstance(receiver_type, RecordType) or isinstance(receiver_type.base, RecordType)
        ):
            layout_name = self._record_layout_name(receiver_type)
            field_name = str(member.value)
            field_type = self._record_field_types[layout_name][field_name]
            field_value = self._emit_record_field_access(receiver, receiver_type, field_name)
            if member.type == ASTType.CLASS_MEMBER_ACCESS and member.children:
                return self._emit_member_access(member, field_value, field_type)
            return field_value
        if not isinstance(receiver_type, (ClassType, GenericType)):
            raise self._error("Class member receiver is not a class")
        if member.type != ASTType.CALL_EXPRESSION:
            layout_name = (
                self._specialized_class_name(receiver_type.base.name, receiver_type.arguments)
                if isinstance(receiver_type, GenericType)
                else receiver_type.name
            )
            field_index = self._class_fields.get(layout_name, {}).get(str(member.value))
            if field_index is None:
                raise self._error(f"Unknown lowered field '{member.value}'")
            field_pointer = self._builder.gep(
                receiver, [ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), field_index + 2)], inbounds=True
            )
            field_value = self._builder.load(field_pointer, name=str(member.value))
            field_type = self._class_field_types[layout_name][str(member.value)]
            if member.type == ASTType.CLASS_MEMBER_ACCESS and member.children:
                return self._emit_member_access(member, field_value, field_type, field_pointer)
            return field_value
        receiver_class_name = receiver_type.base.name if isinstance(receiver_type, GenericType) else receiver_type.name
        owner = (
            self._method_owner(self._current_class, str(member.value))
            if node.value == "super" and self._current_class
            else self._method_owner(receiver_class_name, str(member.value))
        )
        if node.value == "super":
            current_symbol = self._analysis["symbols"].get(self._current_class)
            owner_index = self._method_owner_index if self._method_owner_index is not None else 0
            if current_symbol:
                owner = next(
                    (
                        candidate
                        for candidate in current_symbol.mro[owner_index + 1 :]
                        if isinstance(self._analysis["symbols"].get(candidate), ClassSymbol)
                        and str(member.value) in self._analysis["symbols"][candidate].methods
                    ),
                    owner,
                )
        layout_name = (
            self._specialized_class_name(receiver_type.base.name, receiver_type.arguments)
            if isinstance(receiver_type, GenericType)
            else receiver_type.name
        )
        method_arguments = tuple(member.metadata.get("resolved_type_arguments", ()))
        method_suffix = self._specialized_function_suffix(method_arguments) if method_arguments else None
        layout_function = self.module.globals.get(
            f"{layout_name}.{member.value}.{method_suffix}" if method_suffix else f"{layout_name}.{member.value}"
        )
        specialized = (
            f"{self._current_class}.__{owner}.{member.value}"
            if node.value == "super" and owner and current_symbol is not None and len(current_symbol.bases) > 1
            else (layout_function.name if node.value != "super" and isinstance(layout_function, ir.Function) else None)
        )
        function = self.module.globals.get(specialized) if specialized else None
        if function is None and owner:
            function = self.module.globals.get(
                f"{owner}.{member.value}.{method_suffix}" if method_suffix else f"{owner}.{member.value}"
            )
        if function is None and method_suffix:
            return_type = self._analysis["node_types"].get(id(member))
            parameter_types = tuple(member.metadata.get("bound_argument_types", ()))
            if return_type is not None:
                function = ir.Function(
                    self.module,
                    ir.FunctionType(
                        self._llvm_type(return_type),
                        [receiver.type, *[self._llvm_type(parameter) for parameter in parameter_types]],
                    ),
                    name=f"{layout_name}.{member.value}.{method_suffix}",
                )
        if not isinstance(function, ir.Function):
            raise self._error(f"Cannot lower unresolved method '{member.value}'")
        if receiver.type != function.function_type.args[0]:
            receiver = self._builder.bitcast(receiver, function.function_type.args[0], name="base_receiver")
        arguments, temporaries = self._emit_call_arguments(
            member.children,
            member.metadata.get("bound_arguments"),
            member.metadata.get("bound_argument_names"),
            member.metadata.get("bound_argument_defaults"),
            receiver,
            receiver_type,
            argument_types=member.metadata.get("bound_argument_types"),
            source_indices=member.metadata.get("bound_argument_source_indices"),
        )
        arguments = [receiver, *arguments]
        slot_key = str(member.value)
        if method_suffix:
            root = member.metadata.get("virtual_slot_root", owner)
            slot_key = f"{root}::{member.value}.{method_suffix}"
        if method_suffix and node.value != "super" and slot_key not in self._vtable_slots.get(layout_name, {}):
            result = self._builder.call(function, arguments, name="generic_method_call")
            self._release_call_temporaries(temporaries)
            return result
        if node.value != "super":
            slot_index = self._vtable_slots[layout_name][slot_key]
            vtable_pointer = self._builder.gep(
                self._builder.load(
                    self._builder.gep(
                        receiver, [ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), 1)], inbounds=True
                    ),
                    name="vtable",
                ),
                [ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), slot_index)],
                inbounds=True,
            )
            method_pointer = self._builder.load(vtable_pointer, name="method")
            method_address = self._builder.ptrtoint(method_pointer, ir.IntType(64), name="method_address")
            callee = self._builder.inttoptr(method_address, function.function_type.as_pointer(), name="virtual_method")
            result = self._builder.call(callee, arguments, name="virtual_call")
        else:
            result = self._builder.call(function, arguments, name="method_call")
        self._release_call_temporaries(temporaries)
        return result

    def _trap_on_runtime_failure(self, result, name: str) -> None:
        success = self._builder.icmp_unsigned("!=", result, ir.Constant(result.type, 0), name=f"{name}_ok")
        trap_block = self._builder.function.append_basic_block(f"{name}_trap")
        continue_block = self._builder.function.append_basic_block(f"{name}_continue")
        self._builder.cbranch(success, continue_block, trap_block)
        self._builder.position_at_end(trap_block)
        trap = self.module.globals.get("llvm.trap") or ir.Function(
            self.module, ir.FunctionType(ir.VoidType(), ()), name="llvm.trap"
        )
        self._builder.call(trap, ())
        self._builder.unreachable()
        self._builder.position_at_end(continue_block)

    def _emit_call_arguments(
        self,
        nodes: list[ASTNode],
        bound_arguments: list[ASTNode] | None = None,
        bound_names: tuple[str, ...] | None = None,
        bound_defaults: list[bool] | None = None,
        default_receiver: ir.Value | None = None,
        default_receiver_type: object | None = None,
        argument_types: tuple[object, ...] | None = None,
        source_indices: list[int] | None = None,
    ) -> tuple[list[ir.Value], list[tuple[ir.Value, object]]]:
        """Emit call arguments in their bound parameter order."""
        arguments = []
        temporaries = []
        source_nodes = nodes
        if bound_arguments is not None and source_indices is None:
            source_nodes = bound_arguments
        previous_defaults = self._default_values
        previous_default_types = self._default_types
        self._default_values = {}
        self._default_types = {}
        if default_receiver is not None:
            self._default_values["self"] = default_receiver
            self._default_types["self"] = default_receiver_type
        evaluated: list[ir.Value | None] = [None] * len(bound_arguments or source_nodes)
        for source_index, node in enumerate(source_nodes):
            if node.type == ASTType.NAMED_ARGUMENT:
                parameter_index = source_indices[source_index] if source_indices is not None else source_index
                node = node.children[0]
            else:
                parameter_index = source_indices[source_index] if source_indices is not None else source_index
            expected_type = argument_types[parameter_index] if argument_types is not None else None
            argument = self._emit_expression(node, expected_type)
            if expected_type is not None and not isinstance(expected_type, TypeParameterType):
                expected_llvm_type = self._llvm_type(expected_type)
                if isinstance(argument.type, ir.PointerType) and isinstance(expected_llvm_type, ir.PointerType):
                    if argument.type != expected_llvm_type:
                        argument = self._builder.bitcast(argument, expected_llvm_type, name="argument_cast")
            if parameter_index >= len(evaluated):
                evaluated.extend([None] * (parameter_index + 1 - len(evaluated)))
            evaluated[parameter_index] = argument
            if node.type not in {ASTType.IDENTIFIER, ASTType.CLASS_MEMBER_ACCESS}:
                semantic_type = (
                    argument_types[parameter_index]
                    if argument_types is not None and parameter_index < len(argument_types)
                    else self._analysis["node_types"].get(id(node))
                )
                if self._managed_runtime(semantic_type, "release") is not None:
                    temporaries.append((argument, semantic_type))
            if bound_names is not None and parameter_index < len(bound_names):
                self._default_values[bound_names[parameter_index]] = argument
        if bound_arguments is not None:
            for index, node in enumerate(bound_arguments):
                if evaluated[index] is None:
                    expected_type = argument_types[index] if argument_types is not None else None
                    argument = self._emit_expression(node, expected_type)
                    evaluated[index] = argument
                    if node.type not in {ASTType.IDENTIFIER, ASTType.CLASS_MEMBER_ACCESS}:
                        semantic_type = (
                            argument_types[index]
                            if argument_types is not None
                            else self._analysis["node_types"].get(id(node))
                        )
                        if self._managed_runtime(semantic_type, "release") is not None:
                            temporaries.append((argument, semantic_type))
                    if bound_names is not None and index < len(bound_names):
                        self._default_values[bound_names[index]] = argument
                arguments.append(evaluated[index])
        else:
            arguments = [value for value in evaluated if value is not None]
        self._default_values = previous_defaults
        self._default_types = previous_default_types
        return arguments, temporaries

    def _release_call_temporaries(self, temporaries: list[tuple[ir.Value, object]]) -> None:
        for value, semantic_type in temporaries:
            self._release_managed(value, semantic_type)

    def _guard_nonzero(self, value: ir.Value) -> None:
        zero = ir.Constant(value.type, 0)
        is_zero = self._builder.icmp_signed("==", value, zero, name="division_by_zero")
        trap_block = self._builder.function.append_basic_block("trap_division_by_zero")
        continue_block = self._builder.function.append_basic_block("after_division_guard")
        self._builder.cbranch(is_zero, trap_block, continue_block)
        trap_builder = ir.IRBuilder(trap_block)
        trap = self.module.globals.get("llvm.trap") or ir.Function(
            self.module, ir.FunctionType(ir.VoidType(), ()), name="llvm.trap"
        )
        trap_builder.call(trap, ())
        trap_builder.unreachable()
        self._builder.position_at_end(continue_block)

    def _guard_shift_count(self, value: ir.Value, width: int) -> None:
        zero = ir.Constant(value.type, 0)
        limit = ir.Constant(value.type, width)
        invalid = self._builder.or_(
            self._builder.icmp_signed("<", value, zero, name="negative_shift"),
            self._builder.icmp_signed(">=", value, limit, name="large_shift"),
            name="invalid_shift",
        )
        trap_block = self._builder.function.append_basic_block("trap_invalid_shift")
        continue_block = self._builder.function.append_basic_block("after_shift_guard")
        self._builder.cbranch(invalid, trap_block, continue_block)
        trap_builder = ir.IRBuilder(trap_block)
        trap = self.module.globals.get("llvm.trap") or ir.Function(
            self.module, ir.FunctionType(ir.VoidType(), ()), name="llvm.trap"
        )
        trap_builder.call(trap, ())
        trap_builder.unreachable()
        self._builder.position_at_end(continue_block)

    def _emit_integer_power(self, base: ir.Value, exponent: ir.Value) -> ir.Value:
        function = self._builder.function
        trap_block = function.append_basic_block("trap_negative_exponent")
        initial_block = function.append_basic_block("power_initial")
        loop_block = function.append_basic_block("power_loop")
        result_block = function.append_basic_block("power_result")
        even_block = function.append_basic_block("power_even")
        odd_block = function.append_basic_block("power_odd")
        join_block = function.append_basic_block("power_join")
        square_block = function.append_basic_block("power_square")
        done_block = function.append_basic_block("power_done")

        negative = self._builder.icmp_signed("<", exponent, ir.Constant(exponent.type, 0), name="negative_exponent")
        self._builder.cbranch(negative, trap_block, initial_block)
        trap_builder = ir.IRBuilder(trap_block)
        trap = self.module.globals.get("llvm.trap") or ir.Function(
            self.module, ir.FunctionType(ir.VoidType(), ()), name="llvm.trap"
        )
        trap_builder.call(trap, ())
        trap_builder.unreachable()

        initial_builder = ir.IRBuilder(initial_block)
        initial_builder.branch(loop_block)

        self._builder.position_at_end(loop_block)
        current_base = self._builder.phi(base.type, name="power_base")
        current_exponent = self._builder.phi(exponent.type, name="power_exponent")
        current_result = self._builder.phi(base.type, name="power_result")
        current_base.add_incoming(base, initial_block)
        current_exponent.add_incoming(exponent, initial_block)
        current_result.add_incoming(ir.Constant(base.type, 1), initial_block)
        is_done = self._builder.icmp_signed(
            "==", current_exponent, ir.Constant(exponent.type, 0), name="power_complete"
        )
        self._builder.cbranch(is_done, done_block, result_block)

        self._builder.position_at_end(result_block)
        odd = self._builder.icmp_unsigned(
            "==", self._builder.and_(current_exponent, ir.Constant(exponent.type, 1)), ir.Constant(exponent.type, 1)
        )
        self._builder.cbranch(odd, odd_block, even_block)

        self._builder.position_at_end(odd_block)
        odd_result = self._checked_integer_operation("*", current_result, current_base)
        odd_continue = self._builder.block
        self._builder.branch(join_block)

        self._builder.position_at_end(even_block)
        self._builder.branch(join_block)

        self._builder.position_at_end(join_block)
        next_result = self._builder.phi(base.type, name="next_result")
        next_result.add_incoming(odd_result, odd_continue)
        next_result.add_incoming(current_result, even_block)
        next_exponent = self._builder.lshr(current_exponent, ir.Constant(exponent.type, 1), name="next_exponent")
        no_square = self._builder.icmp_signed(
            "==", next_exponent, ir.Constant(exponent.type, 0), name="power_no_square"
        )
        self._builder.cbranch(no_square, done_block, square_block)

        self._builder.position_at_end(square_block)
        squared_base = self._checked_integer_operation("*", current_base, current_base)
        square_continue = self._builder.block
        self._builder.branch(loop_block)

        current_base.add_incoming(squared_base, square_continue)
        current_exponent.add_incoming(next_exponent, square_continue)
        current_result.add_incoming(next_result, square_continue)

        self._builder.position_at_end(done_block)
        final_result = self._builder.phi(base.type, name="power_value")
        final_result.add_incoming(current_result, loop_block)
        final_result.add_incoming(next_result, join_block)
        return final_result

    def _checked_integer_operation(self, operator: str, left: ir.Value, right: ir.Value) -> ir.Value:
        intrinsic_name = {
            "+": "llvm.sadd.with.overflow",
            "-": "llvm.ssub.with.overflow",
            "*": "llvm.smul.with.overflow",
        }[operator]
        intrinsic_name = f"{intrinsic_name}.i{left.type.width}"
        result_type = ir.LiteralStructType([left.type, ir.IntType(1)])
        intrinsic = self.module.globals.get(intrinsic_name) or ir.Function(
            self.module, ir.FunctionType(result_type, (left.type, left.type)), name=intrinsic_name
        )
        result = self._builder.call(intrinsic, (left, right), name="checked_operation")
        overflowed = self._builder.extract_value(result, 1, name="overflowed")
        trap_block = self._builder.function.append_basic_block("trap_integer_overflow")
        continue_block = self._builder.function.append_basic_block("after_integer_overflow_guard")
        self._builder.cbranch(overflowed, trap_block, continue_block)
        trap_builder = ir.IRBuilder(trap_block)
        trap = self.module.globals.get("llvm.trap") or ir.Function(
            self.module, ir.FunctionType(ir.VoidType(), ()), name="llvm.trap"
        )
        trap_builder.call(trap, ())
        trap_builder.unreachable()
        self._builder.position_at_end(continue_block)
        return self._builder.extract_value(result, 0, name="value")

    def _emit_local_function(
        self, node: ASTNode, signature: FunctionType | None = None, function_name: str | None = None
    ) -> ir.Value:
        declaration = node.value
        signature = self._substitute_type(
            signature or self._analysis["node_types"].get(id(node)), self._type_substitutions
        )
        if not isinstance(signature, FunctionType):
            raise self._error(f"Function '{declaration.name}' is missing a callable signature")
        parameter_names = {parameter.name for parameter in declaration.params}
        body_nodes = list(self._nodes(node.children))
        captures = {
            identifier.value
            for identifier in body_nodes
            if identifier.type == ASTType.IDENTIFIER
            and identifier.value != declaration.name
            and identifier.value not in parameter_names
            and (identifier.value in self._local_semantic_types or identifier.value in self._active_captures)
        }
        captures.update(
            call.value
            for call in body_nodes
            if call.type == ASTType.CALL_EXPRESSION
            and call.value != declaration.name
            and (call.value in self._local_semantic_types or call.value in self._active_captures)
        )
        captures.update(
            access.value
            for access in body_nodes
            if access.type == ASTType.CLASS_MEMBER_ACCESS
            and (access.value in self._local_semantic_types or access.value in self._active_captures)
        )
        name = function_name or f"local.{self._lambda_counter}"
        self._lambda_counter += 1
        capture_names = sorted(captures)
        capture_types = [
            self._local_semantic_types[capture]
            if capture in self._local_semantic_types
            else self._active_captures[capture][1]
            for capture in capture_names
        ]
        environment_type = self.module.context.get_identified_type(f"sigil.env.{name}")
        if environment_type.is_opaque:
            environment_type.set_body(*[self._llvm_type(capture_type) for capture_type in capture_types])
        environment = None
        if capture_names:
            destructor = self._emit_closure_destructor(name, environment_type, capture_types)
            payload_size = self._builder.ptrtoint(
                self._builder.gep(ir.Constant(environment_type.as_pointer(), None), [ir.Constant(ir.IntType(32), 1)]),
                ir.IntType(64),
            )
            allocator_type = ir.FunctionType(
                ir.IntType(8).as_pointer(),
                (ir.IntType(64), ir.FunctionType(ir.VoidType(), (ir.IntType(8).as_pointer(),)).as_pointer()),
            )
            allocator = self.module.globals.get("sigil_closure_alloc") or ir.Function(
                self.module, allocator_type, name="sigil_closure_alloc"
            )
            environment = self._builder.bitcast(
                self._builder.call(allocator, (payload_size, destructor)), environment_type.as_pointer()
            )
            for index, capture_name in enumerate(capture_names):
                field_pointer = self._builder.gep(
                    environment, [ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), index)], inbounds=True
                )
                capture_slot = self._locals.get(capture_name)
                if capture_slot is not None:
                    capture = self._builder.load(capture_slot, name=capture_name)
                else:
                    active_environment, _, active_index = self._active_captures[capture_name]
                    active_field = self._builder.gep(
                        active_environment,
                        [ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), active_index)],
                        inbounds=True,
                    )
                    capture = self._builder.load(active_field, name=capture_name)
                capture_type = self._local_semantic_types.get(capture_name)
                if capture_type is None:
                    capture_type = self._active_captures[capture_name][1]
                self._retain_managed(capture, capture_type)
                self._builder.store(capture, field_pointer)
        function = ir.Function(self.module, self._callable_function_type(signature), name=name)
        saved = (
            self._builder,
            self._locals,
            self._local_semantic_types,
            self._active_captures,
            self._list_locals,
            self._set_locals,
            self._map_locals,
            self._class_locals,
            self._option_locals,
            self._closure_locals,
            self._generic_local_slots,
            getattr(self, "_current_return_type", None),
            getattr(self, "_recursive_functions", {}),
        )
        self._builder = ir.IRBuilder(function.append_basic_block("entry"))
        self._locals = {}
        self._local_semantic_types = {}
        self._active_captures = {}
        self._list_locals, self._set_locals, self._map_locals = [], [], []
        self._class_locals, self._option_locals, self._closure_locals = [], [], {}
        self._generic_local_slots = {}
        self._current_return_type = signature.returns
        if capture_names:
            environment_argument = function.args[0]
            self._active_captures = {
                capture: (
                    self._builder.bitcast(environment_argument, environment_type.as_pointer()),
                    capture_type,
                    index,
                )
                for index, (capture, capture_type) in enumerate(zip(capture_names, capture_types, strict=True))
            }
        self._recursive_functions = {
            declaration.name: (function, function.args[0], signature),
        }
        offset = 1
        for parameter, argument, parameter_type in zip(
            declaration.params, function.args[offset:], signature.parameters, strict=True
        ):
            slot = self._builder.alloca(argument.type, name=parameter.name)
            self._builder.store(argument, slot)
            self._locals[parameter.name] = slot
            self._local_semantic_types[parameter.name] = parameter_type
        emitted = self._emit_function_block(node.children, name)
        if not emitted:
            if signature.returns == NONE:
                self._builder.ret_void()
            else:
                raise self._error(f"Function '{declaration.name}' has no supported return")
        (
            self._builder,
            self._locals,
            self._local_semantic_types,
            self._active_captures,
            self._list_locals,
            self._set_locals,
            self._map_locals,
            self._class_locals,
            self._option_locals,
            self._closure_locals,
            self._generic_local_slots,
            self._current_return_type,
            self._recursive_functions,
        ) = saved
        closure_type = self._callable_value_type(signature)
        closure = self._builder.insert_value(ir.Constant(closure_type, None), function, 0, name="local_function")
        environment_value = (
            self._builder.bitcast(environment, ir.IntType(8).as_pointer())
            if environment is not None
            else self._null_environment()
        )
        return self._builder.insert_value(closure, environment_value, 1, name="local_closure")

    def _emit_lambda(self, node: ASTNode) -> ir.Value:
        declaration = node.value
        signature = self._analysis["node_types"].get(id(node))
        if not isinstance(signature, FunctionType):
            raise self._error("Lambda is missing a callable signature")
        signature = self._substitute_type(signature, self._type_substitutions)
        parameter_names = {parameter.name for parameter in declaration.params}
        body_nodes = list(self._nodes(node.children))
        captures = {identifier.value for identifier in body_nodes if identifier.type == ASTType.IDENTIFIER}
        captures.update(
            call.value
            for call in body_nodes
            if call.type == ASTType.CALL_EXPRESSION and call.value in self._local_semantic_types
        )
        captures.update(
            access.value
            for access in body_nodes
            if access.type == ASTType.CLASS_MEMBER_ACCESS and access.value in self._local_semantic_types
        )
        captures = {
            capture
            for capture in captures
            if capture not in parameter_names
            and (capture in self._local_semantic_types or capture in self._active_captures)
        }
        name = f"lambda.{self._lambda_counter}"
        self._lambda_counter += 1
        capture_names = sorted(captures)
        capture_types = [
            self._local_semantic_types[capture]
            if capture in self._local_semantic_types
            else self._active_captures[capture][1]
            for capture in capture_names
        ]
        environment_type = self.module.context.get_identified_type(f"sigil.env.{name}")
        if environment_type.is_opaque:
            environment_type.set_body(*[self._llvm_type(capture_type) for capture_type in capture_types])
        environment_pointer_type = environment_type.as_pointer()
        environment = None
        if capture_names:
            destructor = self._emit_closure_destructor(name, environment_type, capture_types)
            payload_size = self._builder.ptrtoint(
                self._builder.gep(
                    ir.Constant(environment_type.as_pointer(), None),
                    [ir.Constant(ir.IntType(32), 1)],
                    name="closure_payload_end",
                ),
                ir.IntType(64),
                name="closure_payload_size",
            )
            destructor_type = ir.FunctionType(ir.VoidType(), (ir.IntType(8).as_pointer(),))
            allocator_type = ir.FunctionType(ir.IntType(8).as_pointer(), (ir.IntType(64), destructor_type.as_pointer()))
            allocator = self.module.globals.get("sigil_closure_alloc") or ir.Function(
                self.module, allocator_type, name="sigil_closure_alloc"
            )
            environment = self._builder.bitcast(
                self._builder.call(allocator, (payload_size, destructor), name="closure_alloc"),
                environment_pointer_type,
                name="closure_environment",
            )
            for index, capture_name in enumerate(capture_names):
                field_pointer = self._builder.gep(
                    environment, [ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), index)], inbounds=True
                )
                capture_slot = self._locals.get(capture_name)
                capture_type = self._local_semantic_types.get(capture_name)
                if capture_slot is not None:
                    capture = self._builder.load(capture_slot, name=capture_name)
                else:
                    active_capture = self._active_captures.get(capture_name)
                    if active_capture is None:
                        raise self._error(f"Cannot capture unresolved identifier '{capture_name}'")
                    active_environment, capture_type, active_index = active_capture
                    active_field = self._builder.gep(
                        active_environment,
                        [ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), active_index)],
                        inbounds=True,
                    )
                    capture = self._builder.load(active_field, name=capture_name)
                self._retain_managed(capture, capture_type)
                self._builder.store(capture, field_pointer)
        outer_environment = environment
        function_type = self._callable_function_type(signature)
        function = ir.Function(self.module, function_type, name=name)
        saved_builder = self._builder
        saved_locals = self._locals
        saved_types = self._local_semantic_types
        saved_captures = self._active_captures
        self._builder = ir.IRBuilder(function.append_basic_block("entry"))
        self._locals = {}
        self._local_semantic_types = {}
        self._active_captures = {}
        environment_argument = function.args[0]
        argument_offset = 1
        if capture_names:
            environment = self._builder.bitcast(environment_argument, environment_pointer_type, name="environment")
            self._active_captures = {
                capture_name: (environment, capture_type, index)
                for index, (capture_name, capture_type) in enumerate(zip(capture_names, capture_types, strict=True))
            }
            argument_offset = 1
        for parameter, argument, parameter_type in zip(
            declaration.params, function.args[argument_offset:], signature.parameters, strict=True
        ):
            slot = self._builder.alloca(argument.type, name=parameter.name)
            self._builder.store(argument, slot)
            self._locals[parameter.name] = slot
            self._local_semantic_types[parameter.name] = parameter_type
        managed_parameters = [
            (self._locals[parameter.name], parameter_type)
            for parameter, parameter_type in zip(declaration.params, signature.parameters, strict=True)
            if self._managed_runtime(parameter_type, "release") is not None
        ]
        for slot, parameter_type in managed_parameters:
            self._retain_managed(self._builder.load(slot, name="lambda_parameter"), parameter_type)
        if len(node.children) != 1:
            raise self._error("Only expression-bodied lambdas are lowered")
        value = self._emit_expression(node.children[0])
        if node.children[0].type in {ASTType.IDENTIFIER, ASTType.CLASS_MEMBER_ACCESS}:
            self._retain_managed(value, self._analysis["node_types"].get(id(node.children[0])))
        for slot, parameter_type in managed_parameters:
            self._release_managed(self._builder.load(slot, name="lambda_parameter_to_release"), parameter_type)
        self._builder.ret(value)
        self._builder = saved_builder
        self._locals = saved_locals
        self._local_semantic_types = saved_types
        self._active_captures = saved_captures
        closure_type = self._callable_value_type(signature)
        closure = self._builder.insert_value(ir.Constant(closure_type, None), function, 0, name="closure_function")
        closure_environment = (
            self._builder.bitcast(outer_environment, ir.IntType(8).as_pointer())
            if outer_environment is not None
            else self._null_environment()
        )
        return self._builder.insert_value(closure, closure_environment, 1, name="closure")

    def _emit_closure_destructor(self, name, environment_type, capture_types):
        function = ir.Function(
            self.module,
            ir.FunctionType(ir.VoidType(), (ir.IntType(8).as_pointer(),)),
            name=f"{name}.drop",
        )
        saved_builder = self._builder
        self._builder = ir.IRBuilder(function.append_basic_block("entry"))
        environment = self._builder.bitcast(function.args[0], environment_type.as_pointer())
        for index, capture_type in enumerate(capture_types):
            field_pointer = self._builder.gep(
                environment, [ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), index)], inbounds=True
            )
            self._release_managed(self._builder.load(field_pointer), capture_type)
        self._builder.ret_void()
        self._builder = saved_builder
        return function

    def _print_runtime(self, suffix: str, param_type: ir.Type) -> ir.Function:
        name = f"sigil_print_{suffix}"
        function = self.module.globals.get(name)
        if function is None:
            function = ir.Function(self.module, ir.FunctionType(ir.VoidType(), [param_type]), name=name)
        return function

    def _emit_builtin_range(self, node) -> ir.Value:
        """Lower range(stop), range(start, stop), or range(start, stop, step).

        Produces an opaque sigil.range struct {i32, i32, i32} on the stack
        and returns a pointer to it. The struct is consumed by the for-loop
        emitter in src/codegen/statements.py, which extracts the fields and
        branches on the sign of step to drive ascending or descending
        iteration.
        """
        int32 = ir.IntType(32)
        range_type = self._range_type
        zero = ir.Constant(int32, 0)
        one = ir.Constant(int32, 1)
        if len(node.children) == 1:
            start = zero
            stop = self._emit_expression(node.children[0], INT32)
            step = one
        elif len(node.children) == 2:
            start = self._emit_expression(node.children[0], INT32)
            stop = self._emit_expression(node.children[1], INT32)
            step = one
        else:
            start = self._emit_expression(node.children[0], INT32)
            stop = self._emit_expression(node.children[1], INT32)
            step = self._emit_expression(node.children[2], INT32)
        slot = self._builder.alloca(range_type, name="range")
        undef = ir.Constant(range_type, None)
        with_start = self._builder.insert_value(undef, start, 0, name="range_start")
        with_both = self._builder.insert_value(with_start, stop, 1, name="range_stop")
        final = self._builder.insert_value(with_both, step, 2, name="range_step")
        self._builder.store(final, slot)
        return slot

    def _emit_builtin_print(self, node: ASTNode) -> ir.Value:
        if not node.children:
            raise self._error("print requires exactly one argument")
        value = self._emit_expression(node.children[0])
        llvm_type = value.type
        if isinstance(llvm_type, ir.IntType):
            width = llvm_type.width
            if width == 1:
                runtime = self._print_runtime("bool", ir.IntType(32))
                value = self._builder.zext(value, ir.IntType(32), name="print_bool")
            elif width == 8:
                runtime = self._print_runtime("i32", ir.IntType(32))
                source_type = self._analysis["node_types"].get(id(node.children[0]))
                extension = "zext" if source_type == BYTE else "sext"
                value = getattr(self._builder, extension)(value, ir.IntType(32), name="print_byte")
            elif width == 32:
                runtime = self._print_runtime("i32", llvm_type)
            elif width == 64:
                runtime = self._print_runtime("i64", llvm_type)
            else:
                raise self._error(f"print does not support integer width {width}")
        elif isinstance(llvm_type, ir.FloatType):
            runtime = self._print_runtime("f32", llvm_type)
        elif isinstance(llvm_type, ir.DoubleType):
            runtime = self._print_runtime("f64", llvm_type)
        elif isinstance(llvm_type, ir.PointerType) and llvm_type.pointee == ir.IntType(8):
            runtime = self._print_runtime("string", llvm_type)
        elif self._is_complex_value(value):
            function_type = ir.FunctionType(ir.VoidType(), [ir.DoubleType(), ir.DoubleType()])
            runtime = self.module.globals.get("sigil_print_complex") or ir.Function(
                self.module, function_type, name="sigil_print_complex"
            )
            loaded = self._builder.load(value, name="print_complex")
            real = self._builder.extract_value(loaded, 0, name="print_complex_real")
            imag = self._builder.extract_value(loaded, 1, name="print_complex_imag")
            result = self._builder.call(runtime, (real, imag), name="print_complex_call")
            self._release_call_temporaries([])
            return result
        else:
            raise self._error(f"print does not support argument type {llvm_type}")
        result = self._builder.call(runtime, (value,), name="print_call")
        self._release_call_temporaries([])
        return result

    def _emit_builtin_len(self, node: ASTNode, llvm_type: ir.Type) -> ir.Value:
        if len(node.children) != 1:
            raise self._error("len requires exactly one argument")
        semantic_type = self._analysis["node_types"].get(id(node.children[0]))
        if isinstance(semantic_type, ArrayType):
            return ir.Constant(ir.IntType(32), semantic_type.length)
        value = self._emit_expression(node.children[0])
        int64 = ir.IntType(64)
        int32 = ir.IntType(32)
        collection_type = self._analysis["node_types"].get(id(node.children[0]))
        if isinstance(collection_type, CollectionType):
            kind = "set" if collection_type.name.startswith("set[") else "list"
            runtime_name = f"sigil_{kind}_len"
            runtime = self.module.globals.get(runtime_name) or ir.Function(
                self.module, ir.FunctionType(int64, (ir.IntType(8).as_pointer(),)), name=runtime_name
            )
            raw_length = self._builder.call(runtime, (value,), name="collection_length_raw")
            return self._builder.trunc(raw_length, int32, name="collection_length")
        if isinstance(collection_type, MapType):
            runtime = self.module.globals.get("sigil_map_len") or ir.Function(
                self.module, ir.FunctionType(int64, (ir.IntType(8).as_pointer(),)), name="sigil_map_len"
            )
            raw_length = self._builder.call(runtime, (value,), name="collection_length_raw")
            return self._builder.trunc(raw_length, int32, name="collection_length")
        if isinstance(value.type, ir.PointerType) and value.type.pointee == ir.IntType(8):
            function_type = ir.FunctionType(int64, [value.type])
            runtime = self.module.globals.get("strlen") or ir.Function(self.module, function_type, name="strlen")
            raw_length = self._builder.call(runtime, (value,), name="strlen_call")
            return self._builder.trunc(raw_length, int32, name="string_length")
        raise self._error(f"len does not support argument type {value.type}")

    def _emit_builtin_abs(self, node: ASTNode) -> ir.Value:
        if len(node.children) != 1:
            raise self._error("abs requires exactly one argument")
        value = self._emit_expression(node.children[0])
        llvm_type = value.type
        if isinstance(llvm_type, ir.IntType):
            width = llvm_type.width
            if width not in {8, 32, 64}:
                raise self._error(f"abs does not support integer width {width}")
            minimum = ir.Constant(llvm_type, -(2 ** (width - 1)))
            is_minimum = self._builder.icmp_signed("==", value, minimum, name="abs_int_minimum")
            trap_block = self._builder.function.append_basic_block("trap_abs_minimum")
            continue_block = self._builder.function.append_basic_block("after_abs_minimum")
            self._builder.cbranch(is_minimum, trap_block, continue_block)
            trap_builder = ir.IRBuilder(trap_block)
            trap = self.module.globals.get("llvm.trap") or ir.Function(
                self.module, ir.FunctionType(ir.VoidType(), ()), name="llvm.trap"
            )
            trap_builder.call(trap, ())
            trap_builder.unreachable()
            self._builder.position_at_end(continue_block)
            intrinsic_name = f"llvm.abs.i{width}"
            intrinsic = self.module.globals.get(intrinsic_name) or ir.Function(
                self.module,
                ir.FunctionType(llvm_type, [llvm_type, ir.IntType(1)]),
                name=intrinsic_name,
            )
            return self._builder.call(intrinsic, (value, ir.Constant(ir.IntType(1), 0)), name="abs")
        if isinstance(llvm_type, ir.FloatType):
            intrinsic_name = "llvm.fabs.f32"
            intrinsic = self.module.globals.get(intrinsic_name) or ir.Function(
                self.module, ir.FunctionType(llvm_type, [llvm_type]), name=intrinsic_name
            )
            return self._builder.call(intrinsic, (value,), name="abs")
        if isinstance(llvm_type, ir.DoubleType):
            intrinsic_name = "llvm.fabs.f64"
            intrinsic = self.module.globals.get(intrinsic_name) or ir.Function(
                self.module, ir.FunctionType(llvm_type, [llvm_type]), name=intrinsic_name
            )
            return self._builder.call(intrinsic, (value,), name="abs")
        raise self._error(f"abs does not support argument type {llvm_type}")

    def _emit_builtin_minmax(self, node: ASTNode, *, take_min: bool) -> ir.Value:
        if len(node.children) != 2:
            raise self._error("min/max require exactly two arguments")
        left = self._emit_expression(node.children[0])
        right = self._emit_expression(node.children[1])
        if left.type != right.type:
            raise self._error("min/max arguments must share a type")
        llvm_type = left.type
        predicate = "<" if take_min else ">"
        if isinstance(llvm_type, ir.IntType):
            cmp = self._builder.icmp_signed(predicate, left, right, name="cmp")
            return self._builder.select(cmp, left, right, name="minmax")
        if isinstance(llvm_type, ir.FloatType):
            intrinsic_name = ("llvm.minnum" if take_min else "llvm.maxnum") + ".f32"
            intrinsic = self.module.globals.get(intrinsic_name) or ir.Function(
                self.module, ir.FunctionType(llvm_type, [llvm_type, llvm_type]), name=intrinsic_name
            )
            return self._builder.call(intrinsic, (left, right), name="minmax")
        if isinstance(llvm_type, ir.DoubleType):
            intrinsic_name = ("llvm.minnum" if take_min else "llvm.maxnum") + ".f64"
            intrinsic = self.module.globals.get(intrinsic_name) or ir.Function(
                self.module, ir.FunctionType(llvm_type, [llvm_type, llvm_type]), name=intrinsic_name
            )
            return self._builder.call(intrinsic, (left, right), name="minmax")
        raise self._error(f"min/max do not support argument type {llvm_type}")

    def _is_complex_value(self, value):
        return (
            isinstance(value.type, ir.PointerType)
            and isinstance(value.type.pointee, ir.IdentifiedStructType)
            and value.type.pointee.name == "sigil.complex"
        )

    def _emit_complex_binary(self, operator, left, right):
        complex_type = self._complex_type
        slot = self._builder.alloca(complex_type, name="c_tmp")
        left_value = self._builder.load(left, name="c_load_l") if isinstance(left.type, ir.PointerType) else left
        right_value = self._builder.load(right, name="c_load_r") if isinstance(right.type, ir.PointerType) else right
        real_l = self._builder.extract_value(left_value, 0, name="c_real_l")
        imag_l = self._builder.extract_value(left_value, 1, name="c_imag_l")
        real_r = self._builder.extract_value(right_value, 0, name="c_real_r")
        imag_r = self._builder.extract_value(right_value, 1, name="c_imag_r")
        if operator == "+":
            new_real = self._builder.fadd(real_l, real_r, name="c_add")
            new_imag = self._builder.fadd(imag_l, imag_r, name="c_add")
        elif operator == "-":
            new_real = self._builder.fsub(real_l, real_r, name="c_sub")
            new_imag = self._builder.fsub(imag_l, imag_r, name="c_sub")
        elif operator == "*":
            ac = self._builder.fmul(real_l, real_r, name="c_mul")
            bd = self._builder.fmul(imag_l, imag_r, name="c_mul")
            ad = self._builder.fmul(real_l, imag_r, name="c_mul")
            bc = self._builder.fmul(imag_l, real_r, name="c_mul")
            new_real = self._builder.fsub(ac, bd, name="c_mul")
            new_imag = self._builder.fadd(ad, bc, name="c_mul")
        elif operator == "/":
            cc = self._builder.fmul(real_r, real_r, name="c_div")
            dd = self._builder.fmul(imag_r, imag_r, name="c_div")
            denom = self._builder.fadd(cc, dd, name="c_div")
            self._guard_complex_nonzero(denom)
            ac = self._builder.fmul(real_l, real_r, name="c_div")
            bd = self._builder.fmul(imag_l, imag_r, name="c_div")
            ad = self._builder.fmul(real_l, imag_r, name="c_div")
            bc = self._builder.fmul(imag_l, real_r, name="c_div")
            num_real = self._builder.fadd(ac, bd, name="c_div")
            num_imag = self._builder.fsub(bc, ad, name="c_div")
            new_real = self._builder.fdiv(num_real, denom, name="c_div")
            new_imag = self._builder.fdiv(num_imag, denom, name="c_div")
        else:
            raise self._error(f"Unsupported complex operator '{operator}'")
        result = ir.Constant(complex_type, None)
        result = self._builder.insert_value(result, new_real, 0, name="c_new")
        result = self._builder.insert_value(result, new_imag, 1, name="c_new")
        self._builder.store(result, slot)
        return slot

    def _emit_complex_compare(self, operator, left, right):
        left_value = self._builder.load(left, name="c_eq_l") if isinstance(left.type, ir.PointerType) else left
        right_value = self._builder.load(right, name="c_eq_r") if isinstance(right.type, ir.PointerType) else right
        real_l = self._builder.extract_value(left_value, 0, name="c_eq")
        imag_l = self._builder.extract_value(left_value, 1, name="c_eq")
        real_r = self._builder.extract_value(right_value, 0, name="c_eq")
        imag_r = self._builder.extract_value(right_value, 1, name="c_eq")
        real_eq = self._builder.fcmp_ordered("==", real_l, real_r, name="c_eq")
        imag_eq = self._builder.fcmp_ordered("==", imag_l, imag_r, name="c_eq")
        both = self._builder.and_(real_eq, imag_eq, name="c_eq")
        if operator == "==":
            return both
        return self._builder.not_(both, name="c_ne")

    def _guard_complex_nonzero(self, denom):
        zero = ir.Constant(denom.type, 0.0)
        is_zero = self._builder.fcmp_ordered("==", denom, zero, name="c_divz")
        trap_block = self._builder.function.append_basic_block("complex_div_zero")
        continue_block = self._builder.function.append_basic_block("complex_div_continue")
        self._builder.cbranch(is_zero, trap_block, continue_block)
        self._builder.position_at_end(trap_block)
        trap = self.module.globals.get("llvm.trap") or ir.Function(
            self.module, ir.FunctionType(ir.VoidType(), ()), name="llvm.trap"
        )
        self._builder.call(trap, ())
        self._builder.unreachable()
        self._builder.position_at_end(continue_block)
