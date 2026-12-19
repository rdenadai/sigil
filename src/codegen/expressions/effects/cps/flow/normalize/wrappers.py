"""Lower effectful expression forms through synthetic callable entries."""

from llvmlite import ir

from src.analyzer.symbols import ClassSymbol, FunctionSymbol, VariableSymbol
from src.analyzer.types import NONE, STRING, ClassType, FunctionType, GenericType, IteratorType, RecordType, ResultType
from src.parser.schema import ASTDeclaration, ASTFunctionDeclaration, ASTNode, ASTType, ASTTypeValue

from .statements import StatementCPSCodegenMixin


class WrapperCPSCodegenMixin(StatementCPSCodegenMixin):
    def _cps_free_bindings(self, node, bound=frozenset()):
        """Yield nodes that read a local binding declared outside ``node``.

        Module bindings keep their resolved symbol wherever they are lowered, so
        they are not captures even when a local has the same name.
        """
        if node.type == ASTType.LAMBDA_EXPRESSION:
            bound = bound | {parameter.name for parameter in node.value.params}
        if node.type in {ASTType.IDENTIFIER, ASTType.CLASS_MEMBER_ACCESS, ASTType.CALL_EXPRESSION}:
            symbol = node.metadata.get("resolved_symbol")
            codegen_name = node.metadata.get("codegen_name") or getattr(symbol, "codegen_name", None)
            if str(node.value) not in bound and (codegen_name is None or node.metadata.get("local_function")):
                yield node
        if node.type in {ASTType.MATCH_EXPRESSION, ASTType.MATCH_STATEMENT}:
            yield from self._cps_free_bindings(node.value, bound)
            for arm in node.children:
                arm_bound = bound | set(self._pattern_binding_names(arm.children[0]))
                for child in arm.children[1:]:
                    yield from self._cps_free_bindings(child, arm_bound)
            return
        for child in node.children:
            if node.type == ASTType.CLASS_MEMBER_ACCESS:
                yield from self._cps_free_member_bindings(child, bound)
            else:
                yield from self._cps_free_bindings(child, bound)
        for key in ("junction_receiver_expression", "expanded_expression", "safe_member_access"):
            if isinstance(expression := node.metadata.get(key), ASTNode):
                yield from self._cps_free_bindings(expression, bound)

    def _cps_typed_captures(self, expressions):
        """Type captures by the binding each use resolves to, not by name.

        Sibling scopes can declare one name with different types.
        """
        local_types = getattr(self, "_local_semantic_types", None) or {}
        types, symbols = {}, {}
        for expression in expressions:
            for node in self._cps_free_bindings(expression):
                capture = str(node.value)
                member = node.type == ASTType.CLASS_MEMBER_ACCESS
                symbol = (
                    node.metadata.get("resolved_receiver_symbol") or node.metadata.get("resolved_local_receiver")
                    if member
                    else node.metadata.get("resolved_symbol")
                )
                kind = symbol.type if isinstance(symbol, VariableSymbol) else local_types.get(capture)
                if kind is None:
                    continue
                types[capture] = (
                    self._substitute_type(kind, self._type_substitutions) if self._type_substitutions else kind
                )
                if isinstance(symbol, VariableSymbol):
                    symbols[capture] = symbol
        return list(types.items()), symbols

    def _cps_free_member_bindings(self, member, bound):
        """Skip member names, which are not bindings, but visit call arguments."""
        visit = (
            self._cps_free_member_bindings if member.type == ASTType.CLASS_MEMBER_ACCESS else self._cps_free_bindings
        )
        for child in member.children:
            yield from visit(child, bound)

    def _emit_effectful_terminal_call(self, terminal):
        if (
            terminal.type != ASTType.CALL_EXPRESSION
            or terminal.value not in {"reduce", "each"}
            or not self._is_builtin_call(terminal.value, terminal)
        ):
            return None
        callback_node = terminal.children[-1]
        callback_type = self._node_semantic_type(callback_node)
        if not isinstance(callback_type, FunctionType) or not callback_type.effects - {"Blocking"}:
            return None
        result_type = self._node_semantic_type(terminal)
        if not isinstance(result_type, ResultType):
            return None
        item_type = callback_type.parameters[-1]
        iterator_type = IteratorType(item_type)
        prefix = f".sigil.effect.terminal.{len(self.module.globals)}"
        cursor_name, callback_name = f"{prefix}.cursor", f"{prefix}.callback"
        item_name, result_name = f"{prefix}.item", f"{prefix}.next"
        accumulator_name = f"{prefix}.accumulator"

        def typed(value, kind):
            self._synthetic_node_types[self._keep_synthetic_node(value)] = kind
            self._analysis["node_types"][self._keep_synthetic_node(value)] = kind
            return value

        def identifier(name, kind):
            return typed(ASTNode(ASTType.IDENTIFIER, name), kind)

        item = identifier(item_name, item_type)
        cursor = identifier(cursor_name, iterator_type)
        callback_arguments = [identifier(item_name, item_type)]
        parameter_names = [cursor_name]
        parameter_types = [iterator_type]
        if terminal.value == "reduce":
            accumulator_type = callback_type.parameters[0]
            parameter_names.append(accumulator_name)
            parameter_types.append(accumulator_type)
            callback_arguments.insert(0, identifier(accumulator_name, accumulator_type))
        parameter_names.append(callback_name)
        parameter_types.append(callback_type)
        callback = ASTNode(
            ASTType.CALL_EXPRESSION,
            callback_name,
            callback_arguments,
            metadata={"resolved_symbol": VariableSymbol(callback_name, callback_type)},
        )
        typed(callback, callback_type.returns)
        if terminal.value == "reduce":
            binding = typed(
                ASTNode(ASTType.VARIABLE_DECLARATION, ASTDeclaration(result_name, None), [callback]), accumulator_type
            )
            assignment = ASTNode(
                ASTType.ASSIGNMENT_EXPRESSION,
                children=[identifier(accumulator_name, accumulator_type), identifier(result_name, accumulator_type)],
            )
            body = [binding, assignment]
            result_value = identifier(accumulator_name, accumulator_type)
        else:
            body = [callback]
            result_value = typed(ASTNode(ASTType.NONE_LITERAL), NONE)
        loop = ASTNode(ASTType.FOR_STATEMENT, [item], [item, cursor, *body])
        ok = typed(
            ASTNode(
                ASTType.CALL_EXPRESSION,
                "Ok",
                [result_value],
                metadata={"resolved_symbol": self._analysis["symbols"]["Ok"]},
            ),
            result_type,
        )
        signature = FunctionType(
            prefix,
            tuple(parameter_types),
            result_type,
            tuple(parameter_names),
            effects=callback_type.effects,
        )
        source = ASTNode(
            ASTType.FUNCTION_DECLARATION,
            ASTFunctionDeclaration(prefix, [ASTTypeValue(name, None) for name in parameter_names], None),
            [loop, ASTNode(ASTType.RETURN_STATEMENT, children=[ok])],
            metadata={"cps_normalized": True},
        )
        function = ir.Function(self.module, self._callable_function_type(signature), name=prefix)
        if not self._emit_simple_effect_entry(source, function, signature):
            raise self._error("Continuation lowering does not support this effectful terminal callback")
        iterable = terminal.children[0]
        if not isinstance(self._node_semantic_type(iterable), IteratorType):
            iterable = typed(
                ASTNode(
                    ASTType.CALL_EXPRESSION,
                    "iter",
                    [iterable],
                    metadata={"resolved_symbol": self._analysis["symbols"]["iter"], "is_builtin_call": True},
                ),
                iterator_type,
            )
        return typed(
            ASTNode(
                ASTType.CALL_EXPRESSION,
                prefix,
                [iterable, *terminal.children[1:]],
                metadata={"resolved_symbol": FunctionSymbol(prefix, signature)},
            ),
            result_type,
        )

    def _emit_effectful_terminal_handle(self, node):
        call = self._emit_effectful_terminal_call(self._cps_expand_pipe(node.children[0]))
        if call is None:
            return None
        result_type = self._node_semantic_type(node)
        handled = ASTNode(ASTType.HANDLE_EXPRESSION, children=[call, *node.children[1:]])
        self._synthetic_node_types[self._keep_synthetic_node(handled)] = result_type
        self._analysis["node_types"][self._keep_synthetic_node(handled)] = result_type
        return self._emit_runtime_effect_handle(handled)

    def _emit_composed_handle(self, node):
        computation = self._cps_expand_pipe(node.children[0])
        if computation.type == ASTType.CLASS_MEMBER_ACCESS:
            if computation is not node.children[0]:
                # A pipe into a method call stages the call that the pipe lowers to.
                expanded = ASTNode(
                    ASTType.HANDLE_EXPRESSION, children=[computation, *node.children[1:]], token=node.token
                )
                self._synthetic_node_types[self._keep_synthetic_node(expanded)] = self._node_semantic_type(node)
                self._analysis["node_types"][self._keep_synthetic_node(expanded)] = self._node_semantic_type(node)
                node = expanded
            staged = self._emit_cps_method_argument_handle(node)
            if staged is not None:
                return staged
        elif not self._cps_composable_type(computation.type):
            return None
        if len(node.children) < 2:
            return None
        result_type = self._node_semantic_type(computation)
        if result_type != NONE and not self._cps_supported_operation_result(result_type):
            return None
        effects = set()
        referenced = set()
        for child in self._nodes(computation):
            if child.type == ASTType.PERFORM_EXPRESSION:
                effects.add(str(child.metadata.get("resolved_effect", child.value[0])))
            elif child.type in {ASTType.CALL_EXPRESSION, ASTType.CLASS_MEMBER_ACCESS}:
                if child.type == ASTType.CLASS_MEMBER_ACCESS:
                    referenced.add(str(child.value))
                signature = self._cps_effectful_call(child)
                if signature is not None:
                    effects.update(signature.effects)
            elif child.type == ASTType.IDENTIFIER:
                referenced.add(str(child.value))
        if not effects:
            return None
        captures = [(name, kind) for name, kind in self._local_semantic_types.items() if name in referenced]
        name = f".sigil.effect.composed.{len(self.module.globals)}"
        signature = FunctionType(
            name,
            tuple(kind for _, kind in captures),
            result_type,
            parameter_names=tuple(capture for capture, _ in captures),
            effects=frozenset(effects),
        )
        body = [ASTNode(ASTType.RETURN_STATEMENT, children=[computation])]
        if result_type == NONE:
            # A call returning None runs as a statement, as it would in a function body.
            none = ASTNode(ASTType.NONE_LITERAL)
            self._synthetic_node_types[self._keep_synthetic_node(none)] = NONE
            self._analysis["node_types"][self._keep_synthetic_node(none)] = NONE
            body = [computation, ASTNode(ASTType.RETURN_STATEMENT, children=[none])]
        source = ASTNode(
            ASTType.FUNCTION_DECLARATION,
            ASTFunctionDeclaration(name, [ASTTypeValue(capture, None) for capture, _ in captures], None),
            body,
            metadata={"cps_normalized": True},
        )
        function = ir.Function(self.module, self._callable_function_type(signature), name=name)
        if not self._emit_simple_effect_entry(source, function, signature):
            return None
        arguments = []
        for capture, kind in captures:
            argument = ASTNode(ASTType.IDENTIFIER, capture)
            self._synthetic_node_types[self._keep_synthetic_node(argument)] = kind
            self._analysis["node_types"][self._keep_synthetic_node(argument)] = kind
            arguments.append(argument)
        call = ASTNode(
            ASTType.CALL_EXPRESSION, name, arguments, metadata={"resolved_symbol": FunctionSymbol(name, signature)}
        )
        self._synthetic_node_types[self._keep_synthetic_node(call)] = result_type
        self._analysis["node_types"][self._keep_synthetic_node(call)] = result_type
        handled = ASTNode(ASTType.HANDLE_EXPRESSION, children=[call, *node.children[1:]], token=node.token)
        self._synthetic_node_types[self._keep_synthetic_node(handled)] = self._node_semantic_type(node)
        self._analysis["node_types"][self._keep_synthetic_node(handled)] = self._node_semantic_type(node)
        return self._emit_runtime_effect_handle(handled)

    def _cps_pure_record_literal(self, record):
        if record.type != ASTType.RECORD_LITERAL:
            return False
        record_type = self._node_semantic_type(record)
        if record_type is not None and self._type_substitutions:
            record_type = self._substitute_type(record_type, self._type_substitutions)
        if not isinstance(record_type, RecordType) and not (
            isinstance(record_type, GenericType) and isinstance(record_type.base, RecordType)
        ):
            return False
        if any(field.type == ASTType.SPREAD_EXPRESSION for field in record.children):
            return all(
                self._handle_computation_is_pure(field.children[0]) or self._cps_pure_record_literal(field.children[0])
                for field in record.children
            )
        # The surface rewrite asks before record layouts exist, so read the fields from the declaration.
        base = record_type.base if isinstance(record_type, GenericType) else record_type
        defaults = {
            member.value.name: member.children[0] if member.children else None
            for member in self._record_declaration_node(base.name).children
        }
        supplied = {str(field.value): field.children[0] for field in record.children}
        return all(
            expression is not None
            and (self._handle_computation_is_pure(expression) or self._cps_pure_record_literal(expression))
            for name, default in defaults.items()
            for expression in (supplied.get(name, default),)
        )

    def _emit_effectful_record_call(self, record):
        if record.type != ASTType.RECORD_LITERAL or any(
            field.type == ASTType.SPREAD_EXPRESSION for field in record.children
        ):
            return None
        record_type = self._node_semantic_type(record)
        if record_type is not None and self._type_substitutions:
            record_type = self._substitute_type(record_type, self._type_substitutions)
        if not isinstance(record_type, RecordType) and not (
            isinstance(record_type, GenericType) and isinstance(record_type.base, RecordType)
        ):
            return None
        layout = self._record_layout_name(record_type)
        supplied = {str(field.value): field.children[0] for field in record.children}
        fields = self._record_field_types[layout]
        expressions = {
            name: supplied.get(name, self._record_defaults[layout].get(name))
            for name in dict.fromkeys((*supplied, *fields))
        }
        if any(expression is None for expression in expressions.values()):
            return None
        for field_name, field_type in fields.items():
            expression = expressions[field_name]
            if self._node_semantic_type(expression) is None:
                self._synthetic_node_types[self._keep_synthetic_node(expression)] = field_type
                self._analysis["node_types"][self._keep_synthetic_node(expression)] = field_type
            if expression.type == ASTType.RECORD_LITERAL:
                nested = self._emit_effectful_record_call(expression)
                if nested is not None:
                    expressions[field_name] = nested
                elif self._cps_pure_record_literal(expression):
                    pure = ASTNode(
                        ASTType.RECORD_LITERAL,
                        expression.value,
                        list(expression.children),
                        expression.token,
                        {**expression.metadata, "cps_pure_record": True},
                    )
                    self._synthetic_node_types[self._keep_synthetic_node(pure)] = field_type
                    self._analysis["node_types"][self._keep_synthetic_node(pure)] = field_type
                    expressions[field_name] = pure
        if not any(
            expression.type == ASTType.PERFORM_EXPRESSION or self._cps_effectful_call(expression) is not None
            for expression in expressions.values()
        ) or any(
            expression.type != ASTType.PERFORM_EXPRESSION
            and self._cps_effectful_call(expression) is None
            and not self._handle_computation_is_pure(expression)
            and not (expression.type == ASTType.RECORD_LITERAL and expression.metadata.get("cps_pure_record"))
            for expression in expressions.values()
        ):
            return None
        name = f".sigil.effect.record.{len(self.module.globals)}"
        captures, capture_symbols = self._cps_typed_captures(expressions.values())
        bindings = []
        explicit = []
        effects = set()
        for index, (field_name, expression) in enumerate(expressions.items()):
            field_type = fields[field_name]
            if self._node_semantic_type(expression) is None:
                self._synthetic_node_types[self._keep_synthetic_node(expression)] = field_type
                self._analysis["node_types"][self._keep_synthetic_node(expression)] = field_type
            binding_name = f"{name}.field.{index}"
            identifier = ASTNode(ASTType.IDENTIFIER, binding_name, token=expression.token)
            binding = ASTNode(ASTType.VARIABLE_DECLARATION, ASTDeclaration(binding_name, None), [expression])
            for item in (identifier, binding):
                self._synthetic_node_types[self._keep_synthetic_node(item)] = field_type
                self._analysis["node_types"][self._keep_synthetic_node(item)] = field_type
            bindings.append(binding)
            explicit.append(ASTNode(ASTType.RECORD_FIELD, field_name, [identifier]))
            if expression.type == ASTType.PERFORM_EXPRESSION:
                effects.add(str(expression.metadata.get("resolved_effect", expression.value[0])))
            elif (effectful := self._cps_effectful_call(expression)) is not None:
                effects.update(effectful.effects)
        returned = ASTNode(ASTType.RECORD_LITERAL, record.value, explicit, record.token, {"cps_pure_record": True})
        self._synthetic_node_types[self._keep_synthetic_node(returned)] = record_type
        self._analysis["node_types"][self._keep_synthetic_node(returned)] = record_type
        signature = FunctionType(
            name,
            tuple(kind for _, kind in captures),
            record_type,
            parameter_names=tuple(capture for capture, _ in captures),
            effects=frozenset(effects),
        )
        source = ASTNode(
            ASTType.FUNCTION_DECLARATION,
            ASTFunctionDeclaration(name, [ASTTypeValue(capture, None) for capture, _ in captures], None),
            [*bindings, ASTNode(ASTType.RETURN_STATEMENT, children=[returned])],
            metadata={"cps_normalized": True},
        )
        function = ir.Function(self.module, self._callable_function_type(signature), name=name)
        if not self._emit_sequence_cps_entry(source, function, signature):
            return None
        arguments = []
        for capture, kind in captures:
            symbol = capture_symbols.get(capture) or VariableSymbol(capture, kind)
            argument = ASTNode(ASTType.IDENTIFIER, capture, metadata={"resolved_symbol": symbol})
            self._synthetic_node_types[self._keep_synthetic_node(argument)] = kind
            self._analysis["node_types"][self._keep_synthetic_node(argument)] = kind
            arguments.append(argument)
        call = ASTNode(
            ASTType.CALL_EXPRESSION, name, arguments, metadata={"resolved_symbol": FunctionSymbol(name, signature)}
        )
        self._synthetic_node_types[self._keep_synthetic_node(call)] = record_type
        self._analysis["node_types"][self._keep_synthetic_node(call)] = record_type
        return call

    def _emit_effectful_template_call(self, template):
        if template.type != ASTType.STRING_TEMPLATE:
            return None
        selected = []
        for index, child in enumerate(template.children):
            child_type = self._node_semantic_type(child)
            if not isinstance(child_type, ClassType) or child.type not in {
                ASTType.IDENTIFIER,
                ASTType.CLASS_MEMBER_ACCESS,
            }:
                continue
            owner = self._analysis["symbols"].get(child_type.name)
            method = owner.methods.get("to_string") if isinstance(owner, ClassSymbol) else None
            if method is not None and method.type.effects - {"Blocking"}:
                selected.append((index, child, child_type, owner, method))
        if not selected:
            return None
        selected_indices = {index for index, *_ in selected}
        if any(method.type.returns != STRING for _, _, _, _, method in selected) or any(
            not self._handle_computation_is_pure(child)
            for position, child in enumerate(template.children)
            if position not in selected_indices
        ):
            return None
        name = f".sigil.effect.template.{len(self.module.globals)}"
        rendered = ASTNode(ASTType.STRING_TEMPLATE, template.value, list(template.children), template.token)
        self._synthetic_node_types[self._keep_synthetic_node(rendered)] = STRING
        self._analysis["node_types"][self._keep_synthetic_node(rendered)] = STRING
        bindings = []
        parameters = []
        parameter_types = []
        effects = frozenset()
        selected_by_index = {
            index: (receiver_type, owner, method) for index, _, receiver_type, owner, method in selected
        }
        for index, child in enumerate(template.children):
            if index not in selected_by_index:
                if child.type != ASTType.STRING_LITERAL:
                    piece_type = self._node_semantic_type(child)
                    piece_name = f"{name}.prefix.{index}"
                    piece = ASTNode(ASTType.IDENTIFIER, piece_name)
                    binding = ASTNode(ASTType.VARIABLE_DECLARATION, ASTDeclaration(piece_name, None), [child])
                    for item in (piece, binding):
                        self._synthetic_node_types[self._keep_synthetic_node(item)] = piece_type
                        self._analysis["node_types"][self._keep_synthetic_node(item)] = piece_type
                    rendered.children[index] = piece
                    bindings.append(binding)
                continue
            receiver_type, owner, method = selected_by_index[index]
            position = len(parameters)
            receiver_name = f"{name}.receiver.{position}"
            result_name = f"{name}.piece.{position}"
            method_call = ASTNode(ASTType.CALL_EXPRESSION, "to_string", metadata={"resolved_method_owner": owner.name})
            member = ASTNode(ASTType.CLASS_MEMBER_ACCESS, receiver_name, [method_call])
            piece = ASTNode(ASTType.IDENTIFIER, result_name)
            binding = ASTNode(ASTType.VARIABLE_DECLARATION, ASTDeclaration(result_name, None), [member])
            rendered.children[index] = piece
            for item in (member, piece, binding):
                self._synthetic_node_types[self._keep_synthetic_node(item)] = STRING
                self._analysis["node_types"][self._keep_synthetic_node(item)] = STRING
            bindings.append(binding)
            parameters.append(ASTTypeValue(receiver_name, None))
            parameter_types.append(receiver_type)
            effects |= method.type.effects
        wrapper_signature = FunctionType(
            name,
            tuple(parameter_types),
            STRING,
            parameter_names=tuple(parameter.name for parameter in parameters),
            effects=effects,
        )
        source = ASTNode(
            ASTType.FUNCTION_DECLARATION,
            ASTFunctionDeclaration(name, parameters, None),
            [*bindings, ASTNode(ASTType.RETURN_STATEMENT, children=[rendered])],
            metadata={"cps_normalized": True},
        )
        function = ir.Function(self.module, self._callable_function_type(wrapper_signature), name=name)
        if not self._emit_sequence_cps_entry(source, function, wrapper_signature):
            return None
        call = ASTNode(
            ASTType.CALL_EXPRESSION,
            name,
            [receiver for _, receiver, _, _, _ in selected],
            metadata={"resolved_symbol": FunctionSymbol(name, wrapper_signature)},
        )
        self._synthetic_node_types[self._keep_synthetic_node(call)] = STRING
        self._analysis["node_types"][self._keep_synthetic_node(call)] = STRING
        return call

    def _emit_effectful_literal_handle(self, node):
        if len(node.children) < 2:
            return None
        call = self._emit_effectful_record_call(node.children[0]) or self._emit_effectful_template_call(
            node.children[0]
        )
        if call is None:
            return None
        handled = ASTNode(ASTType.HANDLE_EXPRESSION, children=[call, *node.children[1:]], token=node.token)
        self._synthetic_node_types[self._keep_synthetic_node(handled)] = self._node_semantic_type(node)
        self._analysis["node_types"][self._keep_synthetic_node(handled)] = self._node_semantic_type(node)
        return self._emit_runtime_effect_handle(handled)

    def _rewrite_omitted_default_calls(self, node):
        if node.type == ASTType.COALESCE_EXPRESSION:
            spine = []
            while node.type == ASTType.COALESCE_EXPRESSION:
                spine.append((node, self._rewrite_omitted_default_calls(node.children[0])))
                node = node.children[1]
            fallback = self._rewrite_omitted_default_calls(node)
            for parent, left in reversed(spine):
                fallback = self._rewrite_default_call_children(parent, parent.value, [left, fallback])
            return fallback
        if node.type == ASTType.PIPE_EXPRESSION:
            terminal = self._emit_effectful_terminal_call(self._cps_expand_pipe(node))
            if terminal is not None:
                return terminal
        if node.type == ASTType.CALL_EXPRESSION:
            terminal = self._emit_effectful_terminal_call(node)
            if terminal is not None:
                return terminal
        if node.type == ASTType.RECORD_LITERAL:
            wrapper = self._emit_effectful_record_call(node)
            if wrapper is not None:
                return wrapper
        if node.type == ASTType.STRING_TEMPLATE:
            wrapper = self._emit_effectful_template_call(node)
            if wrapper is not None:
                return wrapper
        if node.type == ASTType.CALL_EXPRESSION:
            wrapper = self._emit_omitted_default_call(node)
            if wrapper is not None:
                return wrapper
        children = [
            self._rewrite_omitted_default_calls(child) if isinstance(child, ASTNode) else child
            for child in node.children
        ]
        if isinstance(node.value, ASTNode):
            value = self._rewrite_omitted_default_calls(node.value)
        elif isinstance(node.value, list):
            value = [
                self._rewrite_omitted_default_calls(item) if isinstance(item, ASTNode) else item for item in node.value
            ]
            if all(item is original for item, original in zip(value, node.value, strict=True)):
                value = node.value
        else:
            value = node.value
        return self._rewrite_default_call_children(node, value, children)

    def _rewrite_default_call_children(self, node, value, children):
        if value is node.value and all(
            child is original for child, original in zip(children, node.children, strict=True)
        ):
            return node
        metadata = dict(node.metadata)
        if node.type == ASTType.CALL_EXPRESSION and metadata.get("bound_arguments") is not None:
            replacements = {id(old): new for old, new in zip(node.children, children, strict=True)}
            metadata["bound_arguments"] = [
                replacements.get(id(argument), argument) for argument in metadata["bound_arguments"]
            ]
        rewritten = ASTNode(node.type, value, children, node.token, metadata)
        semantic_type = self._node_semantic_type(node)
        if semantic_type is not None:
            self._synthetic_node_types[self._keep_synthetic_node(rewritten)] = semantic_type
            self._analysis["node_types"][self._keep_synthetic_node(rewritten)] = semantic_type
        return rewritten

    def _emit_omitted_default_call(self, call):
        symbol = call.metadata.get("resolved_symbol")
        signature = call.metadata.get("specialized_signature") or getattr(symbol, "type", None)
        omitted = call.metadata.get("bound_argument_defaults", ())
        source_indices = call.metadata.get("bound_argument_source_indices", ())
        if (
            call.type != ASTType.CALL_EXPRESSION
            or not isinstance(signature, FunctionType)
            or signature.effects - {"Blocking"}
            or not signature.parameters
            or len(omitted) != len(signature.parameters)
            or len(source_indices) != len(call.children)
            or sorted(source_indices) != [index for index, used in enumerate(omitted) if not used]
        ):
            return None
        arguments = call.metadata.get("bound_arguments", ())
        if len(arguments) != len(signature.parameters) or not self._cps_supported_operation_result(signature.returns):
            return None
        suspended = [
            index
            for index, (used, effects) in enumerate(zip(omitted, signature.default_effects, strict=False))
            if used and effects - {"Blocking"}
        ]
        if (
            not suspended
            or any(not self._cps_stageable_default(arguments[index]) for index in suspended)
            or any(
                not self._handle_computation_is_pure(argument) and index not in suspended
                for index, argument in enumerate(arguments)
            )
        ):
            return None
        name = f".sigil.effect.default.{len(self.module.globals)}"
        captures, _ = self._cps_typed_captures([arguments[index] for index in source_indices])
        bindings = []
        identifiers = [None] * len(arguments)
        order = [*source_indices, *[index for index, used in enumerate(omitted) if used]]
        renamed = {}
        for index in order:
            argument, parameter_type = arguments[index], signature.parameters[index]
            if omitted[index]:
                argument = self._rename_parent_parameter(argument, renamed)
            if self._node_semantic_type(argument) is None:
                self._synthetic_node_types[self._keep_synthetic_node(argument)] = parameter_type
                self._analysis["node_types"][self._keep_synthetic_node(argument)] = parameter_type
            argument_name = f"{name}.argument.{index}"
            identifier = ASTNode(ASTType.IDENTIFIER, argument_name, token=argument.token)
            binding = ASTNode(ASTType.VARIABLE_DECLARATION, ASTDeclaration(argument_name, None), [argument])
            for item in (identifier, binding):
                self._synthetic_node_types[self._keep_synthetic_node(item)] = parameter_type
                self._analysis["node_types"][self._keep_synthetic_node(item)] = parameter_type
            bindings.append(binding)
            identifiers[index] = identifier
            if index < len(signature.parameter_names):
                renamed[signature.parameter_names[index]] = argument_name
        rebound = ASTNode(
            ASTType.CALL_EXPRESSION,
            call.value,
            identifiers,
            call.token,
            {
                **call.metadata,
                "bound_arguments": identifiers,
                "bound_argument_defaults": [False] * len(identifiers),
                "bound_argument_source_indices": list(range(len(identifiers))),
            },
        )
        self._synthetic_node_types[self._keep_synthetic_node(rebound)] = signature.returns
        self._analysis["node_types"][self._keep_synthetic_node(rebound)] = signature.returns
        wrapper_signature = FunctionType(
            name,
            tuple(kind for _, kind in captures),
            signature.returns,
            parameter_names=tuple(capture for capture, _ in captures),
            effects=frozenset().union(*(signature.default_effects[index] for index in suspended)),
        )
        source = ASTNode(
            ASTType.FUNCTION_DECLARATION,
            ASTFunctionDeclaration(name, [ASTTypeValue(capture, None) for capture, _ in captures], None),
            [*bindings, ASTNode(ASTType.RETURN_STATEMENT, children=[rebound])],
            metadata={"cps_normalized": True},
        )
        function = ir.Function(self.module, self._callable_function_type(wrapper_signature), name=name)
        if not self._emit_linear_cps_entry(source, function, wrapper_signature):
            return None
        capture_nodes = []
        for capture, kind in captures:
            identifier = ASTNode(ASTType.IDENTIFIER, capture)
            self._synthetic_node_types[self._keep_synthetic_node(identifier)] = kind
            self._analysis["node_types"][self._keep_synthetic_node(identifier)] = kind
            capture_nodes.append(identifier)
        wrapper = ASTNode(
            ASTType.CALL_EXPRESSION,
            name,
            capture_nodes,
            metadata={"resolved_symbol": FunctionSymbol(name, wrapper_signature)},
        )
        self._synthetic_node_types[self._keep_synthetic_node(wrapper)] = signature.returns
        self._analysis["node_types"][self._keep_synthetic_node(wrapper)] = signature.returns
        return wrapper

    def _emit_omitted_default_handle(self, node):
        wrapper = self._emit_omitted_default_call(node.children[0])
        if wrapper is None:
            return None
        handled = ASTNode(ASTType.HANDLE_EXPRESSION, children=[wrapper, *node.children[1:]], token=node.token)
        self._synthetic_node_types[self._keep_synthetic_node(handled)] = self._node_semantic_type(node)
        self._analysis["node_types"][self._keep_synthetic_node(handled)] = self._node_semantic_type(node)
        return self._emit_runtime_effect_handle(handled)
