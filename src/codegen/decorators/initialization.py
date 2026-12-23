"""Code generation for module-scope and local function decorators."""

from __future__ import annotations

from llvmlite import ir

from src.analyzer.symbols import ClassSymbol
from src.analyzer.types import ClassValueType, FunctionType, NONE
from src.parser.schema import ASTNode, ASTType


class DecoratorCodegenMixin:
    def _decorator_initializer_name(self, declaration: ASTNode | None = None) -> str:
        module_name = getattr(self, "_module_name", None)
        if module_name and declaration is not None:
            index = getattr(self, "_decorator_declaration_indices")[id(declaration)]
            return f"sigil.decorators.init.{module_name}.{index}"
        return f"sigil.decorators.init.{module_name}" if module_name else "sigil.decorators.init"

    def _emit_decorator_initializer_call(self, declaration: ASTNode | None = None) -> None:
        indices = getattr(self, "_decorator_declaration_indices", {})
        if declaration is not None and id(declaration) not in indices:
            return
        function = self.module.globals.get(self._decorator_initializer_name(declaration))
        if isinstance(function, ir.Function):
            self._builder.call(function, ())

    def _emit_decorator_initializer_function(self, declaration: ASTNode | None = None) -> None:
        function = ir.Function(
            self.module,
            ir.FunctionType(ir.VoidType(), ()),
            name=self._decorator_initializer_name(declaration),
        )
        state_names = (
            "_builder",
            "_locals",
            "_local_semantic_types",
            "_list_locals",
            "_set_locals",
            "_map_locals",
            "_class_locals",
            "_option_locals",
            "_expression_temporaries",
            "_closure_locals",
            "_loop_targets",
            "_is_constructor",
            "_is_main",
            "_current_return_type",
            "_current_class",
            "_active_try_handler",
        )
        previous = {name: getattr(self, name, None) for name in state_names}
        for name, value in {
            "_builder": ir.IRBuilder(function.append_basic_block("entry")),
            "_locals": {},
            "_local_semantic_types": {},
            "_list_locals": [],
            "_set_locals": [],
            "_map_locals": [],
            "_class_locals": [],
            "_option_locals": [],
            "_expression_temporaries": [],
            "_closure_locals": {},
            "_loop_targets": [],
            "_is_constructor": False,
            "_is_main": False,
            "_current_return_type": NONE,
            "_current_class": None,
            "_active_try_handler": None,
        }.items():
            setattr(self, name, value)
        try:
            self._emit_decorator_initializers(declaration)
            self._release_lists()
            self._builder.ret_void()
        finally:
            for name, value in previous.items():
                if value is None:
                    self.__dict__.pop(name, None)
                else:
                    setattr(self, name, value)

    def _substitute_decorator_type(self, semantic_type, substitutions):
        if isinstance(semantic_type, ClassValueType):
            return ClassValueType(super()._substitute_type(semantic_type.instance, substitutions))
        return super()._substitute_type(semantic_type, substitutions)

    def _emit_local_decorator_declaration(self, node: ASTNode) -> None:
        decorators: list[ASTNode] = []
        declaration = node
        while declaration.type == ASTType.DECORATOR:
            decorators.append(declaration.value)
            declaration = declaration.children[0]
        if declaration.type != ASTType.FUNCTION_DECLARATION:
            raise self._error("Local decorators currently support function declarations only")
        self._emit_local_function_declaration(declaration)
        if declaration.value.type_parameters:
            calls = {
                (tuple(call.metadata["resolved_type_arguments"]), call.metadata["specialized_signature"])
                for call in self._nodes(self._ast)
                if call.type in {ASTType.CALL_EXPRESSION, ASTType.IDENTIFIER}
                and call.metadata.get("function_declaration_id") == id(declaration)
                and "resolved_type_arguments" in call.metadata
                and "specialized_signature" in call.metadata
            }
            for type_arguments, signature in calls:
                resolved = tuple(
                    self._substitute_decorator_type(argument, self._type_substitutions) for argument in type_arguments
                )
                slot = self._generic_local_slot(id(declaration), resolved)  # type: ignore[attr-defined]
                previous_substitutions = self._type_substitutions
                try:
                    self._type_substitutions = {
                        **previous_substitutions,
                        **dict(zip(declaration.value.type_parameters, resolved, strict=True)),
                    }
                    target_type = self._substitute_decorator_type(signature, self._type_substitutions)
                    self._apply_decorators_to_local_slot(slot, target_type, decorators)
                finally:
                    self._type_substitutions = previous_substitutions
            return

        name = declaration.value.name
        self._apply_decorators_to_local_slot(
            self._locals[name], self._analysis["node_types"][id(declaration)], decorators
        )

    def _apply_decorators_to_local_slot(
        self, slot: ir.Value, target_type: FunctionType, decorators: list[ASTNode]
    ) -> None:
        value = self._builder.load(slot, name="local_decorated_function")
        expressions = [
            (
                expression,
                self._substitute_decorator_type(self._analysis["node_types"][id(expression)], self._type_substitutions),
                self._emit_expression(
                    expression,
                    self._substitute_decorator_type(
                        self._analysis["node_types"][id(expression)], self._type_substitutions
                    ),
                ),
            )
            for expression in decorators
        ]
        for expression, decorator_type, decorator in reversed(expressions):
            function = self._builder.extract_value(decorator, 0, name="local_decorator_function")
            environment = self._builder.extract_value(decorator, 1, name="local_decorator_environment")
            next_value = self._builder.call(function, (environment, value), name="local_decorator_apply")
            self._release_managed(decorator, decorator_type)
            self._release_managed(value, target_type)
            value = next_value
        self._builder.store(value, slot)

    def _emit_decorator_dispatchers(self) -> None:
        for name, slot in self._decorated_function_slots.items():
            function = self.module.globals[name]
            if not isinstance(function, ir.Function):
                raise self._error(f"Missing decorated function dispatcher '{name}'")
            builder = ir.IRBuilder(function.append_basic_block("decorated_dispatch"))
            decorated = builder.load(slot, name="decorated_callable")
            callee = builder.extract_value(decorated, 0, name="decorator_function")
            initialized = builder.icmp_unsigned(
                "!=", callee, ir.Constant(callee.type, None), name="decorator_initialized"
            )
            call_block = function.append_basic_block("decorated_dispatch_call")
            error_block = function.append_basic_block("decorated_dispatch_uninitialized")
            builder.cbranch(initialized, call_block, error_block)
            previous_builder = self._builder
            self._builder = builder
            builder.position_at_end(error_block)
            report = self.module.globals.get("sigil_assert_fail") or ir.Function(
                self.module,
                ir.FunctionType(ir.VoidType(), (ir.IntType(8).as_pointer(),)),
                name="sigil_assert_fail",
            )
            source_name = self._decorated_function_source_names[name]  # type: ignore[attr-defined]
            message = self._emit_string(f"decorated function '{source_name}' called before initialization")
            builder.call(report, (message,))
            trap = self.module.globals.get("llvm.trap") or ir.Function(
                self.module, ir.FunctionType(ir.VoidType(), ()), name="llvm.trap"
            )
            builder.call(trap, ())
            builder.unreachable()
            builder.position_at_end(call_block)
            environment = builder.extract_value(decorated, 1, name="decorator_environment")
            result = builder.call(callee, (environment, *function.args[1:]), name="decorated_call")
            if isinstance(function.function_type.return_type, ir.VoidType):
                builder.ret_void()
            else:
                builder.ret(result)
            self._builder = previous_builder

    def _emit_decorator_initializers(self, declaration: ASTNode | None = None) -> None:
        for node in self._ast.get("body", []):
            if declaration is not None and node is not declaration:
                continue
            decorators = self._decorator_chains.get(id(node))
            if not decorators:
                continue
            if node.type == ASTType.FUNCTION_DECLARATION:
                symbol = self._analysis["symbols"][node.value.name]
                function_name = getattr(symbol, "codegen_name", None) or node.value.name
                if not symbol.type_parameters:
                    self._apply_function_decorators(node, decorators, public_name=function_name)
                    continue
                previous_substitutions = self._type_substitutions
                try:
                    for type_arguments, signature in self._generic_function_specializations(node.value.name).items():
                        self._type_substitutions = dict(zip(symbol.type_parameters, type_arguments, strict=True))
                        public_name = self._specialized_function_name(function_name, type_arguments)
                        self._apply_function_decorators(node, decorators, signature=signature, public_name=public_name)
                finally:
                    self._type_substitutions = previous_substitutions
            elif node.type == ASTType.CLASS_DECLARATION:
                symbol = self._analysis["symbols"][str(node.value)]
                class_name = getattr(symbol, "codegen_name", None) or str(node.value)
                if not symbol.type_parameters:
                    self._apply_class_decorators(node, decorators, class_name=class_name)
                    continue
                previous_substitutions = self._type_substitutions
                try:
                    for type_arguments in self._class_specializations(str(node.value)):
                        self._type_substitutions = dict(zip(symbol.type_parameters, type_arguments, strict=True))
                        specialized_name = self._specialized_class_name(class_name, type_arguments)
                        self._apply_class_decorators(node, decorators, class_name=specialized_name)
                finally:
                    self._type_substitutions = previous_substitutions

    def _apply_function_decorators(
        self,
        node: ASTNode,
        decorators: tuple[ASTNode, ...],
        *,
        signature: FunctionType | None = None,
        public_name: str | None = None,
    ) -> None:
        name = node.value.name
        signature = signature or self._analysis["symbols"][name].type
        symbol = self._analysis["symbols"][name]
        public_name = public_name or getattr(symbol, "codegen_name", None) or name
        original_signature = node.metadata.get("original_signature") or signature
        original_signature = self._substitute_type(original_signature, self._type_substitutions)
        value_type = self._callable_value_type(original_signature)
        original = self.module.globals.get(f"{public_name}.__decorated_original")
        if not isinstance(original, ir.Function):
            raise self._error(f"Missing original function for decorator target '{name}'")
        value = self._builder.insert_value(ir.Constant(value_type, None), original, 0, name="original_callable")
        value = self._builder.insert_value(value, self._null_environment(), 1, name="original_callable_value")

        expressions = [
            (
                expression,
                self._substitute_decorator_type(self._analysis["node_types"][id(expression)], self._type_substitutions),
                self._emit_expression(expression),
            )
            for expression in decorators
        ]
        for expression, decorator_type, decorator in reversed(expressions):
            if not isinstance(decorator_type, FunctionType):
                raise self._error("Function decorator has no callable signature")
            function = self._builder.extract_value(decorator, 0, name="decorator_function")
            environment = self._builder.extract_value(decorator, 1, name="decorator_environment")
            next_value = self._builder.call(function, (environment, value), name="decorator_apply")
            self._release_managed(decorator, decorator_type)
            self._release_managed(value, original_signature)
            value = next_value
            original_signature = decorator_type.returns
        self._builder.store(value, self._decorated_function_slots[public_name])

    def _apply_class_decorators(
        self, node: ASTNode, decorators: tuple[ASTNode, ...], *, class_name: str | None = None
    ) -> None:
        symbol = self._analysis["symbols"].get(str(node.value))
        if not isinstance(symbol, ClassSymbol):
            raise self._error(f"Missing class symbol for decorator target '{node.value}'")
        class_name = class_name or getattr(symbol, "codegen_name", None) or symbol.name
        class_token = self._decorated_class_tokens.get(class_name)
        if class_token is None:
            raise self._error(f"Missing class token for decorator target '{class_name}'")
        value = self._builder.bitcast(class_token, ir.IntType(8).as_pointer(), name="decorated_class_value")
        expressions = [
            (
                expression,
                self._substitute_decorator_type(self._analysis["node_types"][id(expression)], self._type_substitutions),
                self._emit_expression(expression),
            )
            for expression in decorators
        ]
        for expression, decorator_type, decorator in reversed(expressions):
            if not isinstance(decorator_type, FunctionType):
                raise self._error("Class decorator has no callable signature")
            function = self._builder.extract_value(decorator, 0, name="class_decorator_function")
            environment = self._builder.extract_value(decorator, 1, name="class_decorator_environment")
            returned = self._builder.call(function, (environment, value), name="class_decorator_apply")
            self._release_managed(decorator, decorator_type)
            same_class = self._builder.icmp_unsigned("==", returned, value, name="class_decorator_identity")
            apply_block = self._builder.function.append_basic_block("class_decorator_identity_ok")
            error_block = self._builder.function.append_basic_block("class_decorator_identity_error")
            self._builder.cbranch(same_class, apply_block, error_block)
            self._builder.position_at_end(error_block)
            trap = self.module.globals.get("llvm.trap") or ir.Function(
                self.module, ir.FunctionType(ir.VoidType(), ()), name="llvm.trap"
            )
            self._builder.call(trap, ())
            self._builder.unreachable()
            self._builder.position_at_end(apply_block)
