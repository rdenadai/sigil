"""Lowering of main and of the module initializer."""

from __future__ import annotations

from llvmlite import ir

from src.analyzer.symbols import module_initializer_name
from src.analyzer.types import (
    ClassType,
    ResultType,
    NONE,
)
from src.parser.schema import ASTType


class EntryPointCodegenMixin:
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
        self._expression_temporaries = []
        self._closure_locals = {}
        self._loop_targets = []
        self._is_constructor = False
        self._is_main = True
        for module_name in self._module_initializers:
            function_name = module_initializer_name(module_name)
            initializer = self.module.globals.get(function_name)
            if not isinstance(initializer, ir.Function):
                initializer = ir.Function(self.module, ir.FunctionType(ir.VoidType(), ()), name=function_name)
            self._builder.call(initializer, ())
        main_returns_result = node.value.return_type_name == "Result"
        self._current_return_type = ResultType(NONE, ClassType("PipelineError")) if main_returns_result else None
        if not getattr(self, "_module_initializers", ()):
            self._emit_decorator_initializer_call()
        for statement in node.children:
            if statement.type == ASTType.FUNCTION_DECLARATION:
                self._emit_local_function_declaration(statement)
            elif statement.type == ASTType.DECORATOR:
                self._emit_local_decorator_declaration(statement)
            elif statement.type in {ASTType.VARIABLE_DECLARATION, ASTType.CONSTANT_DECLARATION}:
                self._emit_declaration(statement)
            elif statement.type in {ASTType.DESTRUCTURING_DECLARATION, ASTType.DESTRUCTURING_ASSIGNMENT}:
                self._emit_destructuring(statement)  # type: ignore[attr-defined]
            elif statement.type == ASTType.ASSIGNMENT_EXPRESSION:
                value = self._emit_assignment(statement, discard=True)
                if statement.metadata.get("owned_typeops_result"):
                    self._release_expression_temporary(value, self._analysis["node_types"].get(id(statement)))  # type: ignore[attr-defined]
                elif statement.metadata.get("junction_member_write_result_owned"):
                    self._release_managed(value, self._analysis["node_types"].get(id(statement)))
                elif statement.metadata.get("junction_member_write_plan") and statement.children[1].type not in {
                    ASTType.IDENTIFIER,
                    ASTType.CLASS_MEMBER_ACCESS,
                    ASTType.ASSIGNMENT_EXPRESSION,
                }:
                    self._release_managed(value, self._analysis["node_types"].get(id(statement.children[1])))
            elif statement.type in {
                ASTType.CLASS_MEMBER_ACCESS,
                ASTType.CALL_EXPRESSION,
                ASTType.UNARY_EXPRESSION,
                ASTType.TERNARY_EXPRESSION,
                ASTType.TRY_EXPRESSION,
                ASTType.HANDLE_EXPRESSION,
                ASTType.COALESCE_EXPRESSION,
                ASTType.SAFE_MEMBER_EXPRESSION,
            }:
                value = self._emit_expression(
                    statement, self._current_return_type if statement.type == ASTType.TRY_EXPRESSION else None
                )
                if (
                    statement.type != ASTType.CLASS_MEMBER_ACCESS
                    or self._junction_member_expression_owned(statement)
                    or self._member_access_returns_call(statement)
                ):
                    semantic_type = self._analysis["node_types"].get(id(statement))
                    if statement.metadata.get("owned_typeops_result"):
                        self._release_expression_temporary(value, semantic_type)
                    else:
                        self._release_managed(value, semantic_type)
            elif statement.type == ASTType.CONDITIONAL_STATEMENT:
                if self._emit_conditional(statement, "main", is_main=True):
                    return
            elif statement.type == ASTType.MATCH_STATEMENT:
                if self._emit_match_statement(statement, "main", is_main=True):
                    return
            elif statement.type == ASTType.TRY_STATEMENT:
                if self._emit_try_statement(statement, "main", is_main=True):
                    return
            elif statement.type == ASTType.RETURN_STATEMENT:
                value = statement.children[0] if statement.children else None
                if value is not None:
                    if value.type == ASTType.NONE_LITERAL:
                        self._release_lists()
                        builder.ret(ir.Constant(int32, 0))
                        return
                    emitted = self._emit_expression(value, self._current_return_type if main_returns_result else None)
                    if value.metadata.get("owned_typeops_result"):
                        self._forget_expression_temporary(emitted)
                    self._drain_expression_temporaries()
                    self._release_lists()
                    if main_returns_result:
                        builder.ret(self._main_result_status(emitted))
                    else:
                        builder.ret(emitted)
                    return
            elif statement.type == ASTType.ASSERT_STATEMENT:
                self._emit_assert(statement)
            elif statement.type == ASTType.FOR_STATEMENT:
                if self._emit_for(statement, "main", is_main=True):
                    return
            elif statement.type == ASTType.LOOP_STATEMENT:
                self._emit_loop(statement, "main", is_main=True)
                if self._builder.block.is_terminated:
                    return
            elif statement.type not in {ASTType.NEWLINE}:
                raise self._error(f"Unsupported statement in main: {statement.type}")
            self._drain_expression_temporaries()
        self._release_lists()
        builder.ret(ir.Constant(int32, 0))

    def _emit_module_initializer(self) -> None:
        function_name = module_initializer_name(self._module_name)
        function = ir.Function(self.module, ir.FunctionType(ir.VoidType(), ()), name=function_name)
        self._builder = ir.IRBuilder(function.append_basic_block("entry"))
        self._locals = {}
        self._local_semantic_types = {}
        self._list_locals = []
        self._set_locals = []
        self._map_locals = []
        self._class_locals = []
        self._option_locals = []
        self._expression_temporaries = []
        self._closure_locals = {}
        self._loop_targets = []
        self._is_constructor = False
        self._is_main = False
        self._module_initializing = True
        try:
            for statement in self._ast.get("body", []):
                if statement.type in {ASTType.FUNCTION_DECLARATION, ASTType.CLASS_DECLARATION}:
                    self._emit_decorator_initializer_call(statement)
                elif statement.type in {ASTType.VARIABLE_DECLARATION, ASTType.CONSTANT_DECLARATION}:
                    self._emit_declaration(statement)
                elif statement.type in {ASTType.DESTRUCTURING_DECLARATION, ASTType.DESTRUCTURING_ASSIGNMENT}:
                    self._emit_destructuring(statement)  # type: ignore[attr-defined]
                elif statement.type == ASTType.ASSIGNMENT_EXPRESSION:
                    value = self._emit_assignment(statement, discard=True)
                    if statement.metadata.get("owned_typeops_result"):
                        self._release_expression_temporary(value, self._analysis["node_types"].get(id(statement)))  # type: ignore[attr-defined]
                    elif statement.metadata.get("junction_member_write_result_owned"):
                        self._release_managed(value, self._analysis["node_types"].get(id(statement)))
                    elif statement.metadata.get("junction_member_write_plan") and statement.children[1].type not in {
                        ASTType.IDENTIFIER,
                        ASTType.CLASS_MEMBER_ACCESS,
                        ASTType.ASSIGNMENT_EXPRESSION,
                    }:
                        self._release_managed(value, self._analysis["node_types"].get(id(statement.children[1])))
                elif statement.type in {
                    ASTType.CALL_EXPRESSION,
                    ASTType.CLASS_MEMBER_ACCESS,
                    ASTType.COALESCE_EXPRESSION,
                    ASTType.SAFE_MEMBER_EXPRESSION,
                    ASTType.UNARY_EXPRESSION,
                    ASTType.TERNARY_EXPRESSION,
                }:
                    value = self._emit_expression(statement)
                    if (
                        statement.type != ASTType.CLASS_MEMBER_ACCESS
                        or self._junction_member_expression_owned(statement)
                        or self._member_access_returns_call(statement)
                    ):
                        semantic_type = self._analysis["node_types"].get(id(statement))
                        if statement.metadata.get("owned_typeops_result"):
                            self._release_expression_temporary(value, semantic_type)
                        else:
                            self._release_managed(value, semantic_type)
                self._drain_expression_temporaries()
            self._emit_decorator_initializer_call()
            self._builder.ret_void()
        finally:
            self._module_initializing = False
