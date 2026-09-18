"""Expression lowering mixin."""

from __future__ import annotations

import ast

from llvmlite import ir

from src.analyzer.types import (
    ArrayType,
    BYTE,
    COMPLEX,
    INT32,
    ClassType,
    CollectionType,
    FunctionType,
    GenericType,
    RecordType,
    MapType,
    OptionType,
    TupleType,
    UnionType,
)
from src.parser.schema import ASTNode, ASTType


class CoreCodegenMixin:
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
