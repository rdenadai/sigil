"""Statement and function lowering mixin."""

from __future__ import annotations

from llvmlite import ir

from src.analyzer.types import BOOL, FLOAT64, INT32, INT64, STRING, ClassType, CollectionType, FunctionType, MapType
from src.parser.schema import ASTType


class StatementCodegenMixin:
    def _emit_function(self, node):
        declaration = node.value
        symbol = self._analysis["symbols"].get(declaration.name)
        if not symbol or not isinstance(symbol.type, FunctionType):
            raise self._error(f"Missing signature for function '{declaration.name}'")
        function_type = ir.FunctionType(
            self._llvm_type(symbol.type.returns),
            [self._llvm_type(parameter) for parameter in symbol.type.parameters],
        )
        function = ir.Function(self.module, function_type, name=declaration.name)
        self._builder = ir.IRBuilder(function.append_basic_block("entry"))
        self._locals = {}
        self._local_semantic_types = {}
        self._list_locals = []
        self._set_locals = []
        self._map_locals = []
        self._class_locals = []
        self._closure_locals = {}
        self._is_constructor = False
        for parameter, argument, parameter_type in zip(
            declaration.params, function.args, symbol.type.parameters, strict=True
        ):
            slot = self._builder.alloca(argument.type, name=parameter.name)
            self._builder.store(argument, slot)
            self._locals[parameter.name] = slot
            self._local_semantic_types[parameter.name] = parameter_type
            self._retain_managed(argument, parameter_type)
            self._track_managed_local(slot, parameter_type)
        if not self._emit_function_block(node.children, declaration.name):
            raise self._error(f"Function '{declaration.name}' has no supported return")

    def _emit_function_block(self, statements, function_name: str, is_main: bool = False) -> bool:
        for statement in statements:
            if statement.type == ASTType.VARIABLE_DECLARATION:
                self._emit_declaration(statement)
            elif statement.type == ASTType.ASSIGNMENT_EXPRESSION:
                self._emit_assignment(statement)
            elif statement.type == ASTType.CONDITIONAL_STATEMENT:
                if self._emit_conditional(statement, function_name, is_main):
                    return True
            elif statement.type == ASTType.RETURN_STATEMENT:
                if not statement.children and not is_main:
                    raise self._error(f"Function '{function_name}' requires a return value")
                value = (
                    self._emit_expression(statement.children[0])
                    if statement.children
                    else ir.Constant(ir.IntType(32), 0)
                )
                if (
                    statement.children
                    and statement.children[0].type == ASTType.IDENTIFIER
                    and not (self._is_constructor and statement.children[0].value == "self")
                ):
                    self._retain_managed(value, self._local_semantic_types.get(str(statement.children[0].value)))
                self._release_lists()
                self._builder.ret(value)
                return True
            elif is_main and statement.type in {ASTType.CLASS_MEMBER_ACCESS, ASTType.CALL_EXPRESSION}:
                value = self._emit_expression(statement)
                self._release_managed(value, self._analysis["node_types"].get(id(statement)))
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

    def _cleanup_snapshot(self) -> tuple[int, int, int, int, set[str]]:
        return (
            len(self._list_locals),
            len(self._set_locals),
            len(self._map_locals),
            len(self._class_locals),
            set(self._closure_locals),
        )

    def _release_tracked_since(self, snapshot: tuple[int, int, int, int, set[str]]) -> None:
        list_count, set_count, map_count, class_count, closure_names = snapshot
        for slot, semantic_type in self._list_locals[list_count:]:
            self._release_managed(self._builder.load(slot, name="branch_list_to_release"), semantic_type)
        for slot, semantic_type in self._set_locals[set_count:]:
            self._release_managed(self._builder.load(slot, name="branch_set_to_release"), semantic_type)
        for slot, semantic_type in self._map_locals[map_count:]:
            self._release_managed(self._builder.load(slot, name="branch_map_to_release"), semantic_type)
        for slot, semantic_type in self._class_locals[class_count:]:
            self._release_managed(self._builder.load(slot, name="branch_class_to_release"), semantic_type)
        for name in set(self._closure_locals) - closure_names:
            self._release_closure_slot(self._closure_locals[name])

    def _discard_tracked_since(self, snapshot: tuple[int, int, int, int, set[str]]) -> None:
        list_count, set_count, map_count, class_count, closure_names = snapshot
        del self._list_locals[list_count:]
        del self._set_locals[set_count:]
        del self._map_locals[map_count:]
        del self._class_locals[class_count:]
        for name in set(self._closure_locals) - closure_names:
            del self._closure_locals[name]

    def _emit_main(self, node):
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
        self._closure_locals = {}
        self._is_constructor = False
        for statement in node.children:
            if statement.type == ASTType.VARIABLE_DECLARATION:
                self._emit_declaration(statement)
            elif statement.type == ASTType.ASSIGNMENT_EXPRESSION:
                self._emit_assignment(statement)
            elif statement.type in {ASTType.CLASS_MEMBER_ACCESS, ASTType.CALL_EXPRESSION}:
                self._emit_expression(statement)
            elif statement.type == ASTType.CONDITIONAL_STATEMENT:
                if self._emit_conditional(statement, "main", is_main=True):
                    return
            elif statement.type == ASTType.RETURN_STATEMENT:
                value = statement.children[0] if statement.children else None
                if value is not None:
                    emitted = self._emit_expression(value)
                    self._release_lists()
                    builder.ret(emitted)
                    return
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
        elif isinstance(semantic_type, ClassType):
            name = f"sigil_class_{operation}"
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
        runtime = self._managed_runtime(semantic_type, "retain")
        if runtime is None:
            return
        if isinstance(semantic_type, ClassType):
            value = self._builder.bitcast(value, ir.IntType(8).as_pointer(), name="class_to_retain")
        self._builder.call(runtime, (value,))

    def _release_managed(self, value, semantic_type) -> None:
        runtime = self._managed_runtime(semantic_type, "release")
        if runtime is None:
            return
        if isinstance(semantic_type, ClassType):
            value = self._builder.bitcast(value, ir.IntType(8).as_pointer(), name="class_to_release")
        self._builder.call(runtime, (value,))

    def _track_managed_local(self, slot, semantic_type) -> None:
        if isinstance(semantic_type, CollectionType) and semantic_type.name.startswith("list["):
            self._list_locals.append((slot, semantic_type))
        elif isinstance(semantic_type, CollectionType) and semantic_type.name.startswith("set["):
            self._set_locals.append((slot, semantic_type))
        elif isinstance(semantic_type, MapType):
            self._map_locals.append((slot, semantic_type))
        elif isinstance(semantic_type, ClassType):
            self._class_locals.append((slot, semantic_type))

    def _emit_declaration(self, node):
        declaration = node.value
        declared_type = self._analysis["node_types"][id(node)]
        value = self._emit_expression(node.children[0], declared_type)
        if node.children[0].type == ASTType.IDENTIFIER:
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
        if node.children[0].type == ASTType.LAMBDA_EXPRESSION and isinstance(value.type, ir.LiteralStructType):
            self._closure_locals[declaration.name] = slot
        self._track_managed_local(slot, declared_type)

    def _emit_assignment(self, node):
        target = node.children[0]
        if target.type == ASTType.CLASS_MEMBER_ACCESS:
            receiver_slot = self._locals.get(str(target.value))
            receiver_type = self._local_semantic_types.get(str(target.value))
            member = target.children[0]
            if receiver_slot is None or not isinstance(receiver_type, ClassType):
                raise self._error("Cannot lower unresolved class field assignment")
            field_index = self._class_fields.get(receiver_type.name, {}).get(str(member.value))
            if field_index is None:
                raise self._error(f"Unknown lowered field '{member.value}'")
            receiver = self._builder.load(receiver_slot, name=str(target.value))
            field_pointer = self._builder.gep(
                receiver, [ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), field_index + 2)], inbounds=True
            )
            self._builder.store(self._emit_expression(node.children[1]), field_pointer)
            return
        if target.type != ASTType.IDENTIFIER:
            raise self._error("Only local identifier assignment is supported in main")
        slot = self._locals.get(str(target.value))
        if slot is None:
            raise self._error(f"Cannot assign unresolved identifier '{target.value}'")
        value = self._emit_expression(node.children[1])
        target_name = str(target.value)
        target_type = self._local_semantic_types[target_name]
        target_owned = self._managed_runtime(target_type, "release") is not None
        if node.children[1].type == ASTType.IDENTIFIER:
            self._retain_managed(value, target_type)
        if target_owned:
            self._release_managed(self._builder.load(slot, name="value_to_release"), target_type)
        self._builder.store(value, slot)
