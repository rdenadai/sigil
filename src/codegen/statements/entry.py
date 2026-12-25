"""Lowering of main and of the module initializer."""

from __future__ import annotations

from typing import Any

from llvmlite import ir

from src.analyzer.symbols import module_initializer_name
from src.codegen.ffi import FFI_INIT
from src.analyzer.types import ResultType
from src.parser.schema import ASTType


class EntryPointCodegenMixin:
    def _reason_names(self, error_type):
        """Return the address of the names of the variants of an error of std, in their order."""
        pointer = ir.IntType(8).as_pointer()
        table = self.module.globals.get("sigil.main.reasons")
        if table is None:
            variants = self._record_field_types[error_type.name]["reason"].symbol.variants
            names = [self._static_string(name) for name in variants]
            table = ir.GlobalVariable(self.module, ir.ArrayType(pointer, len(names)), name="sigil.main.reasons")
            table.linkage = "private"
            table.global_constant = True
            table.initializer = ir.Constant(table.value_type, names)
        return table.bitcast(pointer)

    def _emit_main(self, node):
        """Emit the program main function."""
        if node.value.is_async:
            self._emit_async_main(node)
            return
        int32 = ir.IntType(32)
        builder = self._emit_main_entry()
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
        # With C exports, the first export call or main runs the initializers; the other one skips them.
        for function_name in [FFI_INIT] if self._ffi_init else map(module_initializer_name, self._module_initializers):
            initializer = self.module.globals.get(function_name)
            if not isinstance(initializer, ir.Function):
                initializer = ir.Function(self.module, ir.FunctionType(ir.VoidType(), ()), name=function_name)
            self._builder.call(initializer, ())
        declared = node.metadata.get("declared_return_type")
        self._current_return_type = declared if isinstance(declared, ResultType) else None
        if not getattr(self, "_module_initializers", ()):
            self._emit_decorator_initializer_call()
        if not self._emit_function_block(node.children, "main", is_main=True):
            self._release_lists()
            builder.ret(ir.Constant(int32, 0))

    def _emit_main_entry(self: Any) -> ir.IRBuilder:
        """Define the C main and return its builder; a program that imports std.system.env keeps its arguments."""
        int32 = ir.IntType(32)
        parameters = (
            (int32, ir.IntType(8).as_pointer().as_pointer()) if "std.system.env" in self._module_initializers else ()
        )
        function = ir.Function(self.module, ir.FunctionType(int32, parameters), name="main")
        self._builder = ir.IRBuilder(function.append_basic_block("entry"))
        self._emit_stack_watch()
        if parameters:
            self._emit_environment_start(*function.args)
        return self._builder

    def _emit_stack_watch(self: Any) -> None:
        """Let the runtime explain a stack overflow. Only the start of a program does, not a library or an evaluation."""
        watch = ir.Function(self.module, ir.FunctionType(ir.VoidType(), ()), name="sigil_stack_watch")
        self._builder.call(watch, ())

    def _emit_environment_start(self: Any, count: ir.Value, values: ir.Value) -> None:
        """Hand the program arguments to std.system.env, before any module initializer can read them."""
        if "std.system.env" in self._module_initializers:
            start_type = ir.FunctionType(ir.VoidType(), (count.type, values.type))
            self._builder.call(ir.Function(self.module, start_type, "sigil_env_start"), (count, values))

    def _emit_module_initializer(self) -> None:
        self._emit_initializer_function(module_initializer_name(self._module_name), self._ast.get("body", []))

    def _emit_initializer_function(self, function_name: str, statements: list) -> None:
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
            for statement in statements:
                if statement.type in {ASTType.FUNCTION_DECLARATION, ASTType.CLASS_DECLARATION}:
                    self._emit_decorator_initializer_call(statement)
                elif statement.type in {ASTType.VARIABLE_DECLARATION, ASTType.CONSTANT_DECLARATION}:
                    self._emit_declaration(statement)
                elif statement.type in {ASTType.DESTRUCTURING_DECLARATION, ASTType.DESTRUCTURING_ASSIGNMENT}:
                    self._emit_destructuring(statement)  # type: ignore[attr-defined]
                elif statement.type == ASTType.ASSIGNMENT_EXPRESSION:
                    self._emit_assignment_statement(statement)  # type: ignore[attr-defined]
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
