"""Statement and function lowering mixin."""

from __future__ import annotations

from llvmlite import ir

from src.analyzer.types import (
    BOOL,
    FLOAT64,
    INT32,
    INT64,
    STRING,
    ClassType,
    CollectionType,
    FunctionType,
    GenericType,
    MapType,
    OptionType,
)
from src.parser.schema import ASTType


class StatementCodegenMixin:
    def _emit_function(self, node, signature=None, function_name=None, type_substitutions=None):
        """Emit LLVM for a top-level function."""
        declaration = node.value
        symbol = self._analysis["symbols"].get(declaration.name)
        if not symbol or not isinstance(symbol.type, FunctionType):
            raise self._error(f"Missing signature for function '{declaration.name}'")
        signature = signature or symbol.type
        function_name = function_name or declaration.name
        function_type = self._callable_function_type(signature)
        function = self.module.globals.get(function_name)
        if not isinstance(function, ir.Function):
            function = ir.Function(self.module, function_type, name=function_name)
        self._builder = ir.IRBuilder(function.append_basic_block("entry"))
        self._locals = {}
        self._local_semantic_types = {}
        self._list_locals = []
        self._set_locals = []
        self._map_locals = []
        self._class_locals = []
        self._option_locals = []
        self._closure_locals = {}
        self._is_constructor = False
        self.__dict__["_current_return_type"] = signature.returns
        for parameter, argument, parameter_type in zip(
            declaration.params, function.args[1:], signature.parameters, strict=True
        ):
            slot = self._builder.alloca(argument.type, name=parameter.name)
            self._builder.store(argument, slot)
            self._locals[parameter.name] = slot
            self._local_semantic_types[parameter.name] = parameter_type
            self._retain_managed(argument, parameter_type)
            self._track_managed_local(slot, parameter_type)
        previous_substitutions = self._type_substitutions
        self._type_substitutions = type_substitutions or {}
        try:
            emitted_return = self._emit_function_block(node.children, declaration.name)
        finally:
            self._type_substitutions = previous_substitutions
        if not emitted_return:
            raise self._error(f"Function '{declaration.name}' has no supported return")

    def _emit_function_block(self, statements, function_name: str, is_main: bool = False) -> bool:
        """Emit statements until a terminator is produced."""
        for statement in statements:
            if statement.type == ASTType.VARIABLE_DECLARATION:
                self._emit_declaration(statement)
            elif statement.type == ASTType.ASSIGNMENT_EXPRESSION:
                self._emit_assignment(statement)
            elif statement.type == ASTType.CONDITIONAL_STATEMENT:
                if self._emit_conditional(statement, function_name, is_main):
                    return True
            elif statement.type == ASTType.RETURN_STATEMENT:
                if self._constructor_inline:
                    self._builder.branch(self._constructor_inline_exit)
                    return True
                if not statement.children and not is_main:
                    if not self._is_constructor:
                        raise self._error(f"Function '{function_name}' requires a return value")
                current_return_type = getattr(self, "_current_return_type", None)
                value = (
                    self._emit_expression(
                        statement.children[0],
                        current_return_type if isinstance(current_return_type, OptionType) else None,
                    )
                    if statement.children
                    else (
                        self._builder.load(self._locals["self"], name="implicit_self")
                        if self._is_constructor
                        else ir.Constant(ir.IntType(32), 0)
                    )
                )
                if (
                    statement.children
                    and statement.children[0].type in {ASTType.IDENTIFIER, ASTType.CLASS_MEMBER_ACCESS}
                    and not (self._is_constructor and statement.children[0].value == "self")
                ):
                    return_type = getattr(self, "_current_return_type", None)
                    self._retain_managed(value, return_type)
                self._release_lists()
                self._builder.ret(value)
                return True
            elif statement.type == ASTType.CALL_EXPRESSION:
                value = self._emit_expression(statement)
                if statement.value != "super":
                    self._release_managed(value, self._analysis["node_types"].get(id(statement)))
            elif statement.type == ASTType.CLASS_MEMBER_ACCESS:
                value = self._emit_expression(statement)
                self._release_managed(value, self._analysis["node_types"].get(id(statement)))
            elif statement.type == ASTType.ASSERT_STATEMENT:
                self._emit_assert(statement)
            elif statement.type not in {ASTType.NEWLINE}:
                raise self._error(f"Unsupported statement in function: {statement.type}")
        return False

    def _emit_conditional(self, node, function_name: str, is_main: bool = False) -> bool:
        merge_block = self._builder.function.append_basic_block("if_merge")
        branch_terminations = []
        has_else = False

        for branch in node.children:
            if branch.type == ASTType.ELSE_STATEMENT:
                has_else = True
                snapshot = self._cleanup_snapshot()
                terminated = self._emit_function_block(branch.children, function_name, is_main)
                branch_terminations.append(terminated)
                if not terminated:
                    self._release_tracked_since(snapshot)
                    self._builder.branch(merge_block)
                self._discard_tracked_since(snapshot)
                break

            then_block = self._builder.function.append_basic_block("if_then")
            next_block = self._builder.function.append_basic_block("if_next")
            condition = self._emit_expression(branch.value)
            self._builder.cbranch(condition, then_block, next_block)

            self._builder.position_at_end(then_block)
            snapshot = self._cleanup_snapshot()
            terminated = self._emit_function_block(branch.children, function_name, is_main)
            branch_terminations.append(terminated)
            if not terminated:
                self._release_tracked_since(snapshot)
                self._builder.branch(merge_block)
            self._discard_tracked_since(snapshot)
            self._builder.position_at_end(next_block)

        if not has_else:
            self._builder.branch(merge_block)
            branch_terminations.append(False)

        if all(branch_terminations):
            self._builder.function.basic_blocks.remove(merge_block)
            return True

        self._builder.position_at_end(merge_block)
        return False

    def _cleanup_snapshot(self) -> tuple[int, int, int, int, int, set[str]]:
        """Capture managed-local tracking state."""
        return (
            len(self._list_locals),
            len(self._set_locals),
            len(self._map_locals),
            len(self._class_locals),
            len(self._option_locals),
            set(self._closure_locals),
        )

    def _release_tracked_since(self, snapshot: tuple[int, int, int, int, int, set[str]]) -> None:
        """Release managed locals tracked after a snapshot."""
        list_count, set_count, map_count, class_count, option_count, closure_names = snapshot
        for slot, semantic_type in self._list_locals[list_count:]:
            self._release_managed(self._builder.load(slot, name="branch_list_to_release"), semantic_type)
        for slot, semantic_type in self._set_locals[set_count:]:
            self._release_managed(self._builder.load(slot, name="branch_set_to_release"), semantic_type)
        for slot, semantic_type in self._map_locals[map_count:]:
            self._release_managed(self._builder.load(slot, name="branch_map_to_release"), semantic_type)
        for slot, semantic_type in self._class_locals[class_count:]:
            self._release_managed(self._builder.load(slot, name="branch_class_to_release"), semantic_type)
        for slot, semantic_type in self._option_locals[option_count:]:
            self._release_managed(self._builder.load(slot, name="branch_option_to_release"), semantic_type)
        for name in set(self._closure_locals) - closure_names:
            self._release_closure_slot(self._closure_locals[name])

    def _discard_tracked_since(self, snapshot: tuple[int, int, int, int, int, set[str]]) -> None:
        """Discard managed-local tracking added after a snapshot."""
        list_count, set_count, map_count, class_count, option_count, closure_names = snapshot
        del self._list_locals[list_count:]
        del self._set_locals[set_count:]
        del self._map_locals[map_count:]
        del self._class_locals[class_count:]
        del self._option_locals[option_count:]
        for name in set(self._closure_locals) - closure_names:
            del self._closure_locals[name]

    def _emit_main(self, node):
        """Emit the program main function."""
        int32 = ir.IntType(32)
        function = ir.Function(self.module, ir.FunctionType(int32, ()), name="main")
        builder = ir.IRBuilder(function.append_basic_block("entry"))
        self._builder = builder
        self._locals = {}
        self._current_class = None
        self._local_semantic_types = {}
        self._list_locals = []
        self._set_locals = []
        self._map_locals = []
        self._class_locals = []
        self._option_locals = []
        self._closure_locals = {}
        self._is_constructor = False
        for statement in node.children:
            if statement.type == ASTType.VARIABLE_DECLARATION:
                self._emit_declaration(statement)
            elif statement.type == ASTType.ASSIGNMENT_EXPRESSION:
                self._emit_assignment(statement)
            elif statement.type in {ASTType.CLASS_MEMBER_ACCESS, ASTType.CALL_EXPRESSION}:
                value = self._emit_expression(statement)
                self._release_managed(value, self._analysis["node_types"].get(id(statement)))
            elif statement.type == ASTType.CONDITIONAL_STATEMENT:
                if self._emit_conditional(statement, "main", is_main=True):
                    return
            elif statement.type == ASTType.RETURN_STATEMENT:
                value = statement.children[0] if statement.children else None
                if value is not None:
                    if value.type == ASTType.NONE_LITERAL:
                        self._release_lists()
                        builder.ret(ir.Constant(int32, 0))
                        return
                    emitted = self._emit_expression(value)
                    self._release_lists()
                    builder.ret(emitted)
                    return
            elif statement.type == ASTType.ASSERT_STATEMENT:
                self._emit_assert(statement)
            elif statement.type not in {ASTType.NEWLINE}:
                raise self._error(f"Unsupported statement in main: {statement.type}")
        self._release_lists()
        builder.ret(ir.Constant(int32, 0))

    def _managed_runtime(self, semantic_type, operation: str):
        if isinstance(semantic_type, CollectionType):
            if not semantic_type.name.startswith(("list[", "set[")):
                return None
            kind = "set" if semantic_type.name.startswith("set[") else "list"
            collection_type, _, suffix = self._collection_abi(semantic_type.element, kind)
            name = f"sigil_{kind}_{suffix}_{operation}"
            function_type = ir.FunctionType(ir.VoidType(), (collection_type.as_pointer(),))
        elif isinstance(semantic_type, MapType):
            map_types = {
                (STRING, INT32): self._map_string_i32_type,
                (INT32, INT32): self._map_i32_i32_type,
                (INT64, INT64): self._map_i64_i64_type,
                (FLOAT64, FLOAT64): self._map_f64_f64_type,
                (BOOL, BOOL): self._map_bool_bool_type,
            }
            map_type = map_types.get((semantic_type.key, semantic_type.value))
            if map_type is None:
                return None
            name = f"sigil_map_{self._map_suffix(semantic_type)}_{operation}"
            function_type = ir.FunctionType(ir.VoidType(), (map_type.as_pointer(),))
        elif isinstance(semantic_type, (ClassType, GenericType)):
            name = f"sigil_class_{operation}"
            function_type = ir.FunctionType(ir.VoidType(), (ir.IntType(8).as_pointer(),))
        elif isinstance(semantic_type, FunctionType):
            name = f"sigil_closure_{operation}"
            function_type = ir.FunctionType(ir.VoidType(), (ir.IntType(8).as_pointer(),))
        else:
            return None
        return self.module.globals.get(name) or ir.Function(self.module, function_type, name=name)

    def _map_suffix(self, semantic_type: MapType) -> str:
        suffixes = {
            (STRING, INT32): "string_i32",
            (INT32, INT32): "i32_i32",
            (INT64, INT64): "i64_i64",
            (FLOAT64, FLOAT64): "f64_f64",
            (BOOL, BOOL): "bool_bool",
        }
        return suffixes[(semantic_type.key, semantic_type.value)]

    def _retain_managed(self, value, semantic_type) -> None:
        """Retain a managed value when its runtime supports it."""
        if isinstance(semantic_type, OptionType):
            runtime = self._managed_runtime(semantic_type.inner, "retain")
            if runtime is None:
                return
            present = self._builder.extract_value(value, 0, name="option_present")
            payload = self._builder.extract_value(value, 1, name="option_payload")
            retain_block = self._builder.function.append_basic_block("retain_option")
            continue_block = self._builder.function.append_basic_block("after_retain_option")
            self._builder.cbranch(present, retain_block, continue_block)
            self._builder.position_at_end(retain_block)
            if isinstance(semantic_type.inner, FunctionType):
                payload = self._builder.extract_value(payload, 1, name="option_callable_environment_to_retain")
            elif isinstance(semantic_type.inner, (ClassType, GenericType)):
                payload = self._builder.bitcast(payload, ir.IntType(8).as_pointer())
            self._builder.call(runtime, (payload,))
            self._builder.branch(continue_block)
            self._builder.position_at_end(continue_block)
            return
        runtime = self._managed_runtime(semantic_type, "retain")
        if runtime is None:
            return
        if isinstance(semantic_type, FunctionType):
            value = self._builder.extract_value(value, 1, name="closure_environment_to_retain")
            self._builder.call(runtime, (value,))
            return
        if isinstance(semantic_type, (ClassType, GenericType)):
            value = self._builder.bitcast(value, ir.IntType(8).as_pointer(), name="class_to_retain")
        self._builder.call(runtime, (value,))

    def _release_managed(self, value, semantic_type) -> None:
        """Release a managed value when its runtime supports it."""
        if isinstance(semantic_type, OptionType):
            runtime = self._managed_runtime(semantic_type.inner, "release")
            if runtime is None:
                return
            present = self._builder.extract_value(value, 0, name="option_present")
            payload = self._builder.extract_value(value, 1, name="option_payload")
            release_block = self._builder.function.append_basic_block("release_option")
            continue_block = self._builder.function.append_basic_block("after_release_option")
            self._builder.cbranch(present, release_block, continue_block)
            self._builder.position_at_end(release_block)
            if isinstance(semantic_type.inner, FunctionType):
                payload = self._builder.extract_value(payload, 1, name="option_callable_environment_to_release")
            elif isinstance(semantic_type.inner, (ClassType, GenericType)):
                payload = self._builder.bitcast(payload, ir.IntType(8).as_pointer())
            self._builder.call(runtime, (payload,))
            self._builder.branch(continue_block)
            self._builder.position_at_end(continue_block)
            return
        runtime = self._managed_runtime(semantic_type, "release")
        if runtime is None:
            return
        if isinstance(semantic_type, FunctionType):
            value = self._builder.extract_value(value, 1, name="closure_environment_to_release")
            self._builder.call(runtime, (value,))
            return
        if isinstance(semantic_type, (ClassType, GenericType)):
            value = self._builder.bitcast(value, ir.IntType(8).as_pointer(), name="class_to_release")
        self._builder.call(runtime, (value,))

    def _track_managed_local(self, slot, semantic_type) -> None:
        """Track a managed local for cleanup."""
        if isinstance(semantic_type, CollectionType) and semantic_type.name.startswith("list["):
            self._list_locals.append((slot, semantic_type))
        elif isinstance(semantic_type, CollectionType) and semantic_type.name.startswith("set["):
            self._set_locals.append((slot, semantic_type))
        elif isinstance(semantic_type, MapType):
            self._map_locals.append((slot, semantic_type))
        elif isinstance(semantic_type, ClassType):
            self._class_locals.append((slot, semantic_type))
        elif isinstance(semantic_type, FunctionType):
            self._closure_locals[str(len(self._closure_locals))] = slot
        elif (
            isinstance(semantic_type, OptionType) and self._managed_runtime(semantic_type.inner, "release") is not None
        ):
            self._option_locals.append((slot, semantic_type))

    def _emit_declaration(self, node):
        """Emit LLVM for a local declaration."""
        declaration = node.value
        declared_type = self._substitute_type(self._analysis["node_types"][id(node)], self._type_substitutions)
        value = self._emit_expression(node.children[0], declared_type)
        if node.children[0].type in {
            ASTType.IDENTIFIER,
            ASTType.CLASS_MEMBER_ACCESS,
            ASTType.ASSIGNMENT_EXPRESSION,
        }:
            self._retain_managed(value, declared_type)
        length = len(node.children[0].children) if node.children[0].type == ASTType.ARRAY_LITERAL else None
        llvm_type = (
            value.type
            if node.children[0].type == ASTType.LAMBDA_EXPRESSION and isinstance(value.type, ir.LiteralStructType)
            else self._llvm_type(declared_type, length=length)
        )
        slot = self._builder.alloca(llvm_type, name=declaration.name)
        self._builder.store(value, slot)
        self._locals[declaration.name] = slot
        self._local_semantic_types[declaration.name] = declared_type
        self._track_managed_local(slot, declared_type)

    def _emit_assignment(self, node):
        """Emit LLVM for an assignment expression."""
        target = node.children[0]
        if target.type == ASTType.CLASS_MEMBER_ACCESS:
            receiver_slot = self._locals.get(str(target.value))
            receiver_type = self._local_semantic_types.get(str(target.value))
            member = target.children[0]
            if receiver_slot is None or not isinstance(receiver_type, (ClassType, GenericType)):
                raise self._error("Cannot lower unresolved class field assignment")
            layout_name = (
                self._specialized_class_name(receiver_type.base.name, receiver_type.arguments)
                if isinstance(receiver_type, GenericType)
                else receiver_type.name
            )
            field_index = self._class_fields.get(layout_name, {}).get(str(member.value))
            if field_index is None:
                raise self._error(f"Unknown lowered field '{member.value}'")
            receiver = self._builder.load(receiver_slot, name=str(target.value))
            field_pointer = self._builder.gep(
                receiver, [ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), field_index + 2)], inbounds=True
            )
            field_type = self._class_field_types[layout_name][str(member.value)]
            operator = node.token.value if node.token is not None else "="
            if operator not in {"=", ":="}:
                current = self._builder.load(field_pointer, name="field_value")
                right_type = field_type.inner if isinstance(field_type, OptionType) else field_type
                right = self._emit_expression(node.children[1], right_type)
                value = self._emit_compound_value(operator, current, right, field_type)
            else:
                value = self._emit_expression(node.children[1], field_type)
            self._retain_managed(value, field_type)
            if not self._is_constructor or str(member.value) in self._constructor_initialized_fields:
                self._release_managed(self._builder.load(field_pointer, name="field_to_release"), field_type)
            self._builder.store(value, field_pointer)
            if self._is_constructor:
                self._constructor_initialized_fields.add(str(member.value))
            if node.children[1].type not in {ASTType.IDENTIFIER, ASTType.CLASS_MEMBER_ACCESS}:
                self._release_managed(value, field_type)
            return value
        if target.type != ASTType.IDENTIFIER:
            raise self._error("Only local identifier assignment is supported in main")
        slot = self._locals.get(str(target.value))
        if slot is None:
            raise self._error(f"Cannot assign unresolved identifier '{target.value}'")
        target_name = str(target.value)
        target_type = self._local_semantic_types[target_name]
        operator = node.token.value if node.token is not None else "="
        if operator not in {"=", ":="}:
            current = self._builder.load(slot, name="current_value")
            right_type = target_type.inner if isinstance(target_type, OptionType) else target_type
            right = self._emit_expression(node.children[1], right_type)
            value = self._emit_compound_value(operator, current, right, target_type)
        else:
            value = self._emit_expression(node.children[1], target_type)
        target_owned = self._managed_runtime(target_type, "release") is not None or (
            isinstance(target_type, OptionType) and self._managed_runtime(target_type.inner, "release") is not None
        )
        if node.children[1].type in {
            ASTType.IDENTIFIER,
            ASTType.CLASS_MEMBER_ACCESS,
            ASTType.ASSIGNMENT_EXPRESSION,
        }:
            self._retain_managed(value, target_type)
        if target_owned:
            self._release_managed(self._builder.load(slot, name="value_to_release"), target_type)
        self._builder.store(value, slot)
        return value

    def _emit_compound_value(self, operator, left, right, semantic_type):
        """Emit the result of a compound assignment."""
        if isinstance(semantic_type, OptionType):
            present = self._builder.extract_value(left, 0, name="compound_option_present")
            payload = self._builder.extract_value(left, 1, name="compound_option_payload")
            present_block = self._builder.function.append_basic_block("compound_option_present")
            none_block = self._builder.function.append_basic_block("compound_option_none")
            merge_block = self._builder.function.append_basic_block("compound_option_merge")
            self._builder.cbranch(present, present_block, none_block)

            self._builder.position_at_end(present_block)
            payload_result = self._emit_scalar_compound_value(operator, payload, right, semantic_type.inner)
            present_value = self._builder.insert_value(
                ir.Constant(self._llvm_type(semantic_type), None),
                ir.Constant(ir.IntType(1), 1),
                0,
            )
            present_value = self._builder.insert_value(present_value, payload_result, 1)
            present_exit = self._builder.block
            self._builder.branch(merge_block)

            self._builder.position_at_end(none_block)
            trap = self.module.globals.get("llvm.trap") or ir.Function(
                self.module, ir.FunctionType(ir.VoidType(), ()), name="llvm.trap"
            )
            self._builder.call(trap, ())
            self._builder.unreachable()

            self._builder.position_at_end(merge_block)
            result = self._builder.phi(self._llvm_type(semantic_type), name="compound_option_value")
            result.add_incoming(present_value, present_exit)
            return result
        return self._emit_scalar_compound_value(operator, left, right, semantic_type)

    def _emit_scalar_compound_value(self, operator, left, right, semantic_type):
        """Emit compound arithmetic for an initialized payload."""
        operator = operator[:-1]
        if isinstance(left.type, ir.IntType) and operator in {"+", "-", "*"}:
            return self._checked_integer_operation(operator, left, right)
        if isinstance(left.type, ir.IntType):
            if operator in {"/", "//", "%"}:
                self._guard_nonzero(right)
                return (
                    self._builder.srem(left, right, name="compound_value")
                    if operator == "%"
                    else self._builder.sdiv(left, right, name="compound_value")
                )
            operations = {
                "&": self._builder.and_,
                "|": self._builder.or_,
                "^": self._builder.xor,
                "<<": self._builder.shl,
                ">>": self._builder.ashr,
            }
            operation = operations.get(operator)
            if operation is not None:
                return operation(left, right, name="compound_value")
        operations = {"+": self._builder.fadd, "-": self._builder.fsub, "*": self._builder.fmul}
        if isinstance(left.type, (ir.FloatType, ir.DoubleType)) and operator == "/":
            return self._builder.fdiv(left, right, name="compound_value")
        operation = operations.get(operator)
        if operation is None:
            raise self._error(f"Unsupported compound assignment operator '{operator}'")
        return operation(left, right, name="compound_value")
