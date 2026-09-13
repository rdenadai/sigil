"""Statement and function lowering mixin."""

from __future__ import annotations

from llvmlite import ir

from src.analyzer.types import ClassType, CollectionType, FunctionType, MapType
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
        for parameter, argument, parameter_type in zip(
            declaration.params, function.args, symbol.type.parameters, strict=True
        ):
            slot = self._builder.alloca(argument.type, name=parameter.name)
            self._builder.store(argument, slot)
            self._locals[parameter.name] = slot
            self._local_semantic_types[parameter.name] = parameter_type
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
                self._release_lists()
                self._builder.ret(value)
                return True
            elif is_main and statement.type in {ASTType.CLASS_MEMBER_ACCESS, ASTType.CALL_EXPRESSION}:
                self._emit_expression(statement)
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
                terminated = self._emit_function_block(branch.children, function_name, is_main)
                branch_terminations.append(terminated)
                if not terminated:
                    self._builder.branch(merge_block)
                break

            then_block = self._builder.function.append_basic_block("if_then")
            next_block = self._builder.function.append_basic_block("if_next")
            condition = self._emit_expression(branch.value)
            self._builder.cbranch(condition, then_block, next_block)

            self._builder.position_at_end(then_block)
            terminated = self._emit_function_block(branch.children, function_name, is_main)
            branch_terminations.append(terminated)
            if not terminated:
                self._builder.branch(merge_block)
            self._builder.position_at_end(next_block)

        if not has_else:
            self._builder.branch(merge_block)
            branch_terminations.append(False)

        if all(branch_terminations):
            self._builder.function.basic_blocks.remove(merge_block)
            return True

        self._builder.position_at_end(merge_block)
        return False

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

    def _emit_declaration(self, node):
        declaration = node.value
        declared_type = self._analysis["node_types"][id(node)]
        value = self._emit_expression(node.children[0], declared_type)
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
        if isinstance(declared_type, CollectionType) and declared_type.name.startswith("list["):
            self._list_locals.append((slot, declared_type))
        if isinstance(declared_type, CollectionType) and declared_type.name.startswith("set["):
            self._set_locals.append((slot, declared_type))
        if isinstance(declared_type, MapType):
            self._map_locals.append((slot, declared_type))
        if isinstance(declared_type, ClassType):
            self._class_locals.append(slot)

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
        self._builder.store(self._emit_expression(node.children[1]), slot)
