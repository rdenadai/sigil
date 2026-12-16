"""Preserve evaluated expression prefixes across a suspension."""

from llvmlite import ir

from src.analyzer.symbols import ClassSymbol, FunctionSymbol, VariableSymbol
from src.analyzer.types import (
    BOOL,
    COMPLEX,
    NONE,
    STRING,
    ClassType,
    FunctionType,
    GenericType,
    IteratorType,
    RecordType,
    ResultType,
)
from src.lexer.token import TokenKeyword
from src.parser.schema import ASTDeclaration, ASTFunctionDeclaration, ASTNode, ASTType, ASTTypeValue

from .statements import StatementCPSCodegenMixin


class NormalizeCPSCodegenMixin(StatementCPSCodegenMixin):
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
            self._synthetic_node_types[id(value)] = kind
            self._analysis["node_types"][id(value)] = kind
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
        self._synthetic_node_types[id(handled)] = result_type
        self._analysis["node_types"][id(handled)] = result_type
        return self._emit_runtime_effect_handle(handled)

    def _emit_composed_handle(self, node):
        computation = self._cps_expand_pipe(node.children[0])
        if computation.type == ASTType.CLASS_MEMBER_ACCESS:
            return self._emit_cps_method_argument_handle(node)
        if len(node.children) < 2 or not self._cps_composable_type(computation.type):
            return None
        result_type = self._node_semantic_type(computation)
        if not self._cps_supported_operation_result(result_type):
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
        source = ASTNode(
            ASTType.FUNCTION_DECLARATION,
            ASTFunctionDeclaration(name, [ASTTypeValue(capture, None) for capture, _ in captures], None),
            [ASTNode(ASTType.RETURN_STATEMENT, children=[computation])],
            metadata={"cps_normalized": True},
        )
        function = ir.Function(self.module, self._callable_function_type(signature), name=name)
        if not self._emit_simple_effect_entry(source, function, signature):
            return None
        arguments = []
        for capture, kind in captures:
            argument = ASTNode(ASTType.IDENTIFIER, capture)
            self._synthetic_node_types[id(argument)] = kind
            self._analysis["node_types"][id(argument)] = kind
            arguments.append(argument)
        call = ASTNode(
            ASTType.CALL_EXPRESSION, name, arguments, metadata={"resolved_symbol": FunctionSymbol(name, signature)}
        )
        self._synthetic_node_types[id(call)] = result_type
        self._analysis["node_types"][id(call)] = result_type
        handled = ASTNode(ASTType.HANDLE_EXPRESSION, children=[call, *node.children[1:]], token=node.token)
        self._synthetic_node_types[id(handled)] = self._node_semantic_type(node)
        self._analysis["node_types"][id(handled)] = self._node_semantic_type(node)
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
        layout = self._record_layout_name(record_type)
        if any(field.type == ASTType.SPREAD_EXPRESSION for field in record.children):
            return all(
                self._handle_computation_is_pure(field.children[0]) or self._cps_pure_record_literal(field.children[0])
                for field in record.children
            )
        supplied = {str(field.value): field.children[0] for field in record.children}
        return all(
            expression is not None
            and (self._handle_computation_is_pure(expression) or self._cps_pure_record_literal(expression))
            for name in self._record_field_types[layout]
            for expression in (supplied.get(name, self._record_defaults[layout].get(name)),)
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
                self._synthetic_node_types[id(expression)] = field_type
                self._analysis["node_types"][id(expression)] = field_type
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
                    self._synthetic_node_types[id(pure)] = field_type
                    self._analysis["node_types"][id(pure)] = field_type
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
                self._synthetic_node_types[id(expression)] = field_type
                self._analysis["node_types"][id(expression)] = field_type
            binding_name = f"{name}.field.{index}"
            identifier = ASTNode(ASTType.IDENTIFIER, binding_name, token=expression.token)
            binding = ASTNode(ASTType.VARIABLE_DECLARATION, ASTDeclaration(binding_name, None), [expression])
            for item in (identifier, binding):
                self._synthetic_node_types[id(item)] = field_type
                self._analysis["node_types"][id(item)] = field_type
            bindings.append(binding)
            explicit.append(ASTNode(ASTType.RECORD_FIELD, field_name, [identifier]))
            if expression.type == ASTType.PERFORM_EXPRESSION:
                effects.add(str(expression.metadata.get("resolved_effect", expression.value[0])))
            elif (effectful := self._cps_effectful_call(expression)) is not None:
                effects.update(effectful.effects)
        returned = ASTNode(ASTType.RECORD_LITERAL, record.value, explicit, record.token, {"cps_pure_record": True})
        self._synthetic_node_types[id(returned)] = record_type
        self._analysis["node_types"][id(returned)] = record_type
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
            self._synthetic_node_types[id(argument)] = kind
            self._analysis["node_types"][id(argument)] = kind
            arguments.append(argument)
        call = ASTNode(
            ASTType.CALL_EXPRESSION, name, arguments, metadata={"resolved_symbol": FunctionSymbol(name, signature)}
        )
        self._synthetic_node_types[id(call)] = record_type
        self._analysis["node_types"][id(call)] = record_type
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
        self._synthetic_node_types[id(rendered)] = STRING
        self._analysis["node_types"][id(rendered)] = STRING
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
                        self._synthetic_node_types[id(item)] = piece_type
                        self._analysis["node_types"][id(item)] = piece_type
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
                self._synthetic_node_types[id(item)] = STRING
                self._analysis["node_types"][id(item)] = STRING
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
        self._synthetic_node_types[id(call)] = STRING
        self._analysis["node_types"][id(call)] = STRING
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
        self._synthetic_node_types[id(handled)] = self._node_semantic_type(node)
        self._analysis["node_types"][id(handled)] = self._node_semantic_type(node)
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
            self._synthetic_node_types[id(rewritten)] = semantic_type
            self._analysis["node_types"][id(rewritten)] = semantic_type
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
                self._synthetic_node_types[id(argument)] = parameter_type
                self._analysis["node_types"][id(argument)] = parameter_type
            argument_name = f"{name}.argument.{index}"
            identifier = ASTNode(ASTType.IDENTIFIER, argument_name, token=argument.token)
            binding = ASTNode(ASTType.VARIABLE_DECLARATION, ASTDeclaration(argument_name, None), [argument])
            for item in (identifier, binding):
                self._synthetic_node_types[id(item)] = parameter_type
                self._analysis["node_types"][id(item)] = parameter_type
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
        self._synthetic_node_types[id(rebound)] = signature.returns
        self._analysis["node_types"][id(rebound)] = signature.returns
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
            self._synthetic_node_types[id(identifier)] = kind
            self._analysis["node_types"][id(identifier)] = kind
            capture_nodes.append(identifier)
        wrapper = ASTNode(
            ASTType.CALL_EXPRESSION,
            name,
            capture_nodes,
            metadata={"resolved_symbol": FunctionSymbol(name, wrapper_signature)},
        )
        self._synthetic_node_types[id(wrapper)] = signature.returns
        self._analysis["node_types"][id(wrapper)] = signature.returns
        return wrapper

    def _emit_omitted_default_handle(self, node):
        wrapper = self._emit_omitted_default_call(node.children[0])
        if wrapper is None:
            return None
        handled = ASTNode(ASTType.HANDLE_EXPRESSION, children=[wrapper, *node.children[1:]], token=node.token)
        self._synthetic_node_types[id(handled)] = self._node_semantic_type(node)
        self._analysis["node_types"][id(handled)] = self._node_semantic_type(node)
        return self._emit_runtime_effect_handle(handled)

    def _cps_normalized_prefix(self, node):
        if self._cps_safe_perform(node) is not None:
            return True
        if (
            node.type == ASTType.COALESCE_EXPRESSION
            and self._handle_computation_is_pure(node.children[0])
            and self._cps_coalesce_fallback_supported(node.children[1])
        ):
            return True
        if node.type == ASTType.CALL_EXPRESSION and any(
            not self._handle_computation_is_pure(argument) for argument in node.children
        ):
            return False
        if self._handle_computation_is_pure(node):
            return True
        performed = self._cps_performed_expression(node)
        return (
            performed is not None
            and all(self._handle_computation_is_pure(argument) for argument in performed.children)
            or self._cps_effectful_call(node) is not None
        )

    def _cps_normalized_operands(self, expression):
        result_type = self._node_semantic_type(expression)
        receiver = expression.metadata.get("junction_receiver_expression")
        if (
            expression.type == ASTType.CLASS_MEMBER_ACCESS
            and isinstance(receiver, ASTNode)
            and not self._handle_computation_is_pure(receiver)
        ):
            return [], receiver, []
        if expression.metadata.get("implicit_conversion") and not self._handle_computation_is_pure(
            expression.children[0]
        ):
            return [], expression.children[0], []
        if (
            expression.type == ASTType.CALL_EXPRESSION
            and expression.value in {"Ok", "Err"}
            and isinstance(result_type, ResultType)
            and len(expression.children) == 1
            and (
                expression.children[0].type == ASTType.PERFORM_EXPRESSION
                or self._cps_effectful_call(expression.children[0]) is not None
                or self._cps_normalized_operands(expression.children[0]) is not None
                or self._cps_embedded_conditional(expression.children[0])
            )
        ):
            return [], expression.children[0], []
        if expression.type == ASTType.CAST_EXPRESSION and result_type == COMPLEX:
            for index in reversed(range(len(expression.children))):
                child = expression.children[index]
                if (
                    child.type == ASTType.PERFORM_EXPRESSION
                    or self._cps_normalized_operands(child) is not None
                    or self._cps_effectful_call(child) is not None
                    or self._cps_embedded_conditional(child)
                ):
                    return expression.children[:index], child, expression.children[index + 1 :]
        if expression.type == ASTType.PERFORM_EXPRESSION and self._cps_supported_operation_result(result_type):
            performed = [
                index
                for index, argument in enumerate(expression.children)
                if argument.type == ASTType.PERFORM_EXPRESSION
                or self._cps_effectful_call(argument) is not None
                or self._cps_normalized_operands(argument) is not None
                or self._cps_embedded_conditional(argument)
            ]
            if performed:
                index = performed[-1]
                return expression.children[:index], expression.children[index], expression.children[index + 1 :]
        if expression.type in {
            ASTType.LIST_LITERAL,
            ASTType.TUPLE_LITERAL,
            ASTType.ARRAY_LITERAL,
            ASTType.SET_LITERAL,
        } and self._cps_supported_operation_result(result_type):
            children = [
                child.children[0] if child.type == ASTType.SPREAD_EXPRESSION else child for child in expression.children
            ]
            performed = [
                index
                for index, child in enumerate(children)
                if child.type == ASTType.PERFORM_EXPRESSION
                or self._cps_effectful_call(child) is not None
                or self._cps_normalized_operands(child) is not None
                or self._cps_embedded_conditional(child)
            ]
            if performed:
                index = performed[-1]
                return expression.children[:index], children[index], expression.children[index + 1 :]
        if expression.type == ASTType.RECORD_LITERAL and self._cps_supported_operation_result(result_type):
            if not any(child.type == ASTType.SPREAD_EXPRESSION for child in expression.children):
                supplied = {str(child.value) for child in expression.children}
                # A generic template has no layout of its own; its specializations are checked when emitted.
                fields = self._record_field_types.get(self._record_layout_name(result_type))
                if fields is not None and supplied != set(fields):
                    return None
            children = [
                child.children[0]
                if child.type in {ASTType.RECORD_FIELD, ASTType.NAMED_ARGUMENT, ASTType.SPREAD_EXPRESSION}
                else child
                for child in expression.children
            ]
            performed = [
                index
                for index, child in enumerate(children)
                if child.type == ASTType.PERFORM_EXPRESSION
                or self._cps_effectful_call(child) is not None
                or self._cps_normalized_operands(child) is not None
                or self._cps_embedded_conditional(child)
            ]
            if performed:
                index = performed[-1]
                operands = [
                    original if original.type == ASTType.SPREAD_EXPRESSION else child
                    for original, child in zip(expression.children, children, strict=True)
                ]
                return operands[:index], children[index], operands[index + 1 :]
        if expression.type == ASTType.CALL_EXPRESSION and self._cps_supported_operation_result(result_type):
            symbol = expression.metadata.get("resolved_symbol")
            signature = expression.metadata.get("specialized_signature") or getattr(symbol, "type", None)
            if not isinstance(signature, FunctionType) or any(
                omitted and effects - {"Blocking"}
                for omitted, effects in zip(
                    expression.metadata.get("bound_argument_defaults", ()), signature.default_effects, strict=False
                )
            ):
                return None
            children = [
                child.children[0] if child.type in {ASTType.NAMED_ARGUMENT, ASTType.SPREAD_EXPRESSION} else child
                for child in expression.children
            ]
            performed = [
                index
                for index, child in enumerate(children)
                if child.type == ASTType.PERFORM_EXPRESSION
                or self._cps_effectful_call(child) is not None
                or self._cps_normalized_operands(child) is not None
                or self._cps_performed_expression(child) is not None
                or self._cps_embedded_conditional(child)
            ]
            if performed:
                index = performed[-1]
                operands = [
                    original if original.type == ASTType.SPREAD_EXPRESSION else child
                    for original, child in zip(expression.children, children, strict=True)
                ]
                return operands[:index], children[index], operands[index + 1 :]
        if expression.type == ASTType.UNARY_EXPRESSION and result_type == COMPLEX:
            return self._cps_unary_operands(expression)
        if expression.type == ASTType.CAST_EXPRESSION and result_type == STRING:
            return self._cps_unary_operands(expression)
        if not self._cps_scalar_type(result_type) or result_type == NONE:
            return None
        if expression.type == ASTType.CHAINED_COMPARISON_EXPRESSION:
            return self._cps_chained_operands(expression)
        if expression.type in {ASTType.CAST_EXPRESSION, ASTType.UNARY_EXPRESSION}:
            return self._cps_unary_operands(expression)
        if expression.type == ASTType.BINARY_EXPRESSION and len(expression.children) == 2:
            operator = (
                expression.value[1]
                if isinstance(expression.value, list) and len(expression.value) == 3
                else expression.value
            )
            if (
                result_type != BOOL
                and isinstance(operator, str)
                and operator in {"+", "-", "*", "/", "//", "%", "&", "|", "^", "<<", ">>", "**"}
            ):
                if (
                    expression.children[1].type == ASTType.PERFORM_EXPRESSION
                    or self._cps_effectful_call(expression.children[1]) is not None
                    or self._cps_normalized_operands(expression.children[1]) is not None
                    or self._cps_embedded_conditional(expression.children[1])
                ):
                    return expression.children[:1], expression.children[1], expression.children[2:]
                left = expression.children[0]
                if self._handle_computation_is_pure(expression.children[1]) and (
                    left.type == ASTType.PERFORM_EXPRESSION
                    or self._cps_effectful_call(left) is not None
                    or self._cps_normalized_operands(left) is not None
                    or self._cps_embedded_conditional(left)
                ):
                    return [], left, expression.children[1:]
        if expression.type == ASTType.LOGICAL_EXPRESSION and len(expression.children) == 2:
            if (
                result_type == BOOL
                and isinstance(expression.value, str)
                and expression.value in {"==", "!=", "<", ">", "<=", ">="}
                and (
                    expression.children[1].type == ASTType.PERFORM_EXPRESSION
                    or self._cps_effectful_call(expression.children[1]) is not None
                    or self._cps_normalized_operands(expression.children[1]) is not None
                    or self._cps_embedded_conditional(expression.children[1])
                )
            ):
                return expression.children[:1], expression.children[1], expression.children[2:]
            if (
                result_type == BOOL
                and isinstance(expression.value, str)
                and expression.value in {"==", "!=", "<", ">", "<=", ">="}
                and self._handle_computation_is_pure(expression.children[1])
                and (
                    expression.children[0].type == ASTType.PERFORM_EXPRESSION
                    or self._cps_effectful_call(expression.children[0]) is not None
                    or self._cps_normalized_operands(expression.children[0]) is not None
                    or self._cps_embedded_conditional(expression.children[0])
                )
            ):
                return [], expression.children[0], expression.children[1:]
        return None

    def _cps_embedded_conditional(self, expression):
        if self._cps_safe_perform(expression) is not None:
            return True
        if expression.type == ASTType.MATCH_EXPRESSION and isinstance(expression.value, ASTNode):
            return not self._handle_computation_is_pure(expression.value) or any(
                not self._handle_computation_is_pure(arm.children[-1])
                or len(arm.children) == 3
                and not self._handle_computation_is_pure(arm.children[1])
                for arm in expression.children
            )
        if (
            expression.type == ASTType.LOGICAL_EXPRESSION
            and expression.value in {TokenKeyword.AND, TokenKeyword.OR}
            and len(expression.children) == 2
        ):
            return any(not self._handle_computation_is_pure(child) for child in expression.children)
        return expression.type == ASTType.COALESCE_EXPRESSION and (
            self._cps_safe_perform(expression.children[0]) is not None
            or self._cps_normalized_prefix(expression)
            or not self._handle_computation_is_pure(expression.children[0])
            and (
                self._handle_computation_is_pure(expression.children[1])
                or self._cps_coalesce_fallback_supported(expression.children[1])
            )
        )

    def _cps_specialize_method_default(self, node, substitutions):
        copies = {}

        def clone(value, bindings):
            if isinstance(value, list):
                return [clone(item, bindings) for item in value]
            if not isinstance(value, ASTNode):
                return value
            copy_key = (id(value), tuple(sorted(bindings.items())))
            if copy_key in copies:
                return copies[copy_key]
            result = ASTNode(value.type, value.value, [], value.token, dict(value.metadata))
            copies[copy_key] = result
            result.value = clone(value.value, bindings)
            result.children = [clone(child, bindings) for child in value.children]
            nested_bindings = {
                **bindings,
                **{
                    name: self._substitute_type(kind, bindings)
                    for name, kind in value.metadata.get("default_type_substitutions", {}).items()
                },
            }
            if "bound_arguments" in result.metadata:
                result.metadata["bound_arguments"] = [
                    clone(argument, nested_bindings if omitted else bindings)
                    for argument, omitted in zip(
                        value.metadata["bound_arguments"],
                        value.metadata.get("bound_argument_defaults", [False] * len(value.metadata["bound_arguments"])),
                        strict=True,
                    )
                ]
            if "default_type_substitutions" in result.metadata:
                result.metadata["default_type_substitutions"] = {
                    name: self._substitute_type(kind, bindings)
                    for name, kind in value.metadata["default_type_substitutions"].items()
                }
            if "expanded_expression" in result.metadata:
                result.metadata["expanded_expression"] = clone(value.metadata["expanded_expression"], bindings)
            for key in ("resolved_type_arguments", "bound_argument_types"):
                if key in result.metadata:
                    result.metadata[key] = tuple(self._substitute_type(kind, bindings) for kind in result.metadata[key])
            if "specialized_signature" in result.metadata:
                result.metadata["specialized_signature"] = self._substitute_type(
                    result.metadata["specialized_signature"], bindings
                )
            kind = self._node_semantic_type(value)
            if kind is not None:
                kind = self._substitute_type(kind, bindings)
                self._synthetic_node_types[id(result)] = kind
                self._analysis["node_types"][id(result)] = kind
            return result

        return clone(node, substitutions)

    def _cps_normalize_method_defaults(self, statement, expression, position):
        if expression.type != ASTType.CLASS_MEMBER_ACCESS or len(expression.children) != 1:
            return None
        member = expression.children[0]
        if member.type != ASTType.CALL_EXPRESSION:
            return None
        omitted = member.metadata.get("bound_argument_defaults", ())
        arguments = member.metadata.get("bound_arguments", ())
        names = member.metadata.get("bound_argument_names", ())
        kinds = member.metadata.get("bound_argument_types", ())
        indices = member.metadata.get("bound_argument_source_indices", ())
        if (
            not arguments
            or len(arguments) != len(omitted)
            or len(arguments) != len(names)
            or len(arguments) != len(kinds)
            or len(indices)
            != sum(
                len(self._node_semantic_type(child).elements) if child.type == ASTType.SPREAD_EXPRESSION else 1
                for child in member.children
            )
            or not (
                any(
                    used and not self._cps_cleanup_expression_is_synchronous(argument)
                    for argument, used in zip(arguments, omitted, strict=True)
                )
                or any(not self._handle_computation_is_pure(child) for child in member.children)
            )
        ):
            return None
        renamed = {"self": expression.value}
        identifiers = [None] * len(arguments)
        bindings = []
        source_offset = 0
        ordered = []
        for source in member.children:
            if source.type != ASTType.SPREAD_EXPRESSION:
                ordered.append((indices[source_offset], None))
                source_offset += 1
                continue
            tuple_type = self._node_semantic_type(source)
            spread_indices = indices[source_offset : source_offset + len(tuple_type.elements)]
            ordered.append((spread_indices, source.children[0]))
            source_offset += len(tuple_type.elements)
        ordered.extend((index, None) for index, used in enumerate(omitted) if used)
        for index, spread_source in ordered:
            if spread_source is not None:
                name = f".sigil.effect.method.spread.{position}.{len(bindings)}"
                reference = ASTNode(ASTType.IDENTIFIER, name, token=spread_source.token)
                binding = ASTNode(ASTType.VARIABLE_DECLARATION, ASTDeclaration(name, None), [spread_source])
                for item in (reference, binding):
                    self._synthetic_node_types[id(item)] = self._node_semantic_type(spread_source)
                    self._analysis["node_types"][id(item)] = self._node_semantic_type(spread_source)
                normalized = self._cps_normalize_statement(binding, name)
                bindings.extend(normalized if normalized is not None else [binding])
                projected, references = self._cps_method_spread_bindings(reference, index, kinds, name)
                for element_index, identifier in zip(index, references, strict=True):
                    identifiers[element_index] = identifier
                    renamed[names[element_index]] = identifier.value
                bindings.extend(projected)
                continue
            argument = arguments[index]
            if omitted[index]:
                argument = self._rename_parent_parameter(argument, renamed)
                substitutions = member.metadata.get("default_type_substitutions", {})
                if substitutions:
                    substitutions = {
                        name: self._substitute_type(kind, self._type_substitutions)
                        for name, kind in substitutions.items()
                    }
                    argument = self._cps_specialize_method_default(argument, substitutions)
            kind = kinds[index]
            if self._type_substitutions:
                kind = self._substitute_type(kind, self._type_substitutions)
            if not self._cps_supported_operation_result(kind):
                return None
            name = f".sigil.effect.method.default.{position}.{index}"
            identifier = ASTNode(ASTType.IDENTIFIER, name, token=argument.token)
            binding = ASTNode(ASTType.VARIABLE_DECLARATION, ASTDeclaration(name, None), [argument], argument.token)
            for item in (identifier, binding):
                self._synthetic_node_types[id(item)] = kind
                self._analysis["node_types"][id(item)] = kind
            normalized = self._cps_normalize_statement(binding, f"{position}.argument.{index}")
            bindings.extend(normalized if normalized is not None else [binding])
            identifiers[index] = identifier
            renamed[names[index]] = name
        metadata = {
            **member.metadata,
            "bound_arguments": identifiers,
            "bound_argument_defaults": [False] * len(identifiers),
            "bound_argument_source_indices": list(range(len(identifiers))),
        }
        rebound = ASTNode(member.type, member.value, identifiers, member.token, metadata)
        returned = ASTNode(expression.type, expression.value, [rebound], expression.token, dict(expression.metadata))
        for item in (rebound, returned):
            self._synthetic_node_types[id(item)] = self._node_semantic_type(expression)
            self._analysis["node_types"][id(item)] = self._node_semantic_type(expression)
        children = (
            [statement.children[0], returned]
            if statement.type == ASTType.ASSIGNMENT_EXPRESSION
            else [returned, *statement.children[1:]]
        )
        rewritten = ASTNode(statement.type, statement.value, children, statement.token, dict(statement.metadata))
        if statement.type in {ASTType.VARIABLE_DECLARATION, ASTType.CONSTANT_DECLARATION}:
            self._synthetic_node_types[id(rewritten)] = self._node_semantic_type(statement)
            self._analysis["node_types"][id(rewritten)] = self._node_semantic_type(statement)
        return [*bindings, rewritten]

    def _cps_normalize_statement(self, statement, position):
        if (
            statement.type in {ASTType.DESTRUCTURING_DECLARATION, ASTType.DESTRUCTURING_ASSIGNMENT}
            and len(statement.children) == 2
            and (
                statement.children[0].type == ASTType.PERFORM_EXPRESSION
                or self._cps_effectful_call(statement.children[0]) is not None
            )
        ):
            performed = statement.children[0]
            kind = self._node_semantic_type(performed)
            if self._cps_supported_operation_result(kind):
                name = f".sigil.effect.destructure.{position}"
                identifier = ASTNode(ASTType.IDENTIFIER, name, token=performed.token)
                binding = ASTNode(ASTType.VARIABLE_DECLARATION, ASTDeclaration(name, None), [performed])
                for item in (identifier, binding):
                    self._synthetic_node_types[id(item)] = kind
                    self._analysis["node_types"][id(item)] = kind
                destructure = ASTNode(
                    statement.type,
                    statement.value,
                    [identifier, statement.children[1]],
                    statement.token,
                    dict(statement.metadata),
                )
                return [binding, destructure]
        if (
            statement.type == ASTType.ASSIGNMENT_EXPRESSION
            and len(statement.children) == 2
            and statement.children[1].type == ASTType.PERFORM_EXPRESSION
        ):
            performed = statement.children[1]
            kind = self._node_semantic_type(performed)
            if self._cps_supported_operation_result(kind):
                name = f".sigil.effect.assignment.{position}"
                identifier = ASTNode(ASTType.IDENTIFIER, name, token=performed.token)
                binding = ASTNode(ASTType.VARIABLE_DECLARATION, ASTDeclaration(name, None), [performed])
                for item in (identifier, binding):
                    self._synthetic_node_types[id(item)] = kind
                    self._analysis["node_types"][id(item)] = kind
                assignment = ASTNode(
                    statement.type,
                    statement.value,
                    [statement.children[0], identifier],
                    statement.token,
                    dict(statement.metadata),
                )
                return [binding, assignment]
        if (
            statement.type == ASTType.CALL_EXPRESSION
            and statement.value == "print"
            and len(statement.children) > 1
            and statement.metadata.get("builtin_spread_arguments") is not None
            and not self._handle_computation_is_pure(statement)
        ):
            stages, arguments = [], []
            for index, argument in enumerate(statement.children):
                source = argument.children[0] if argument.type == ASTType.SPREAD_EXPRESSION else argument
                kind = self._node_semantic_type(source)
                name = f".sigil.effect.print.{position}.{index}"
                identifier = ASTNode(ASTType.IDENTIFIER, name, token=source.token)
                binding = ASTNode(ASTType.VARIABLE_DECLARATION, ASTDeclaration(name, None), [source])
                for item in (identifier, binding):
                    self._synthetic_node_types[id(item)] = kind
                    self._analysis["node_types"][id(item)] = kind
                staged = self._cps_normalize_statement(binding, f"{position}.{index}")
                stages.extend(staged or [binding])
                if argument.type == ASTType.SPREAD_EXPRESSION:
                    rewritten = ASTNode(
                        argument.type, argument.value, [identifier], argument.token, dict(argument.metadata)
                    )
                    self._synthetic_node_types[id(rewritten)] = self._node_semantic_type(argument)
                    self._analysis["node_types"][id(rewritten)] = self._node_semantic_type(argument)
                    arguments.append(rewritten)
                else:
                    arguments.append(identifier)
            printed = ASTNode(statement.type, statement.value, arguments, statement.token, dict(statement.metadata))
            self._synthetic_node_types[id(printed)] = self._node_semantic_type(statement)
            self._analysis["node_types"][id(printed)] = self._node_semantic_type(statement)
            return [*stages, printed]
        if (
            statement.type == ASTType.CALL_EXPRESSION
            and statement.value == "print"
            and len(statement.children) == 1
            and not self._handle_computation_is_pure(statement.children[0])
        ):
            argument = statement.children[0]
            performed = argument.children[0] if argument.type == ASTType.SPREAD_EXPRESSION else argument
            kind = self._node_semantic_type(performed)
            if self._cps_supported_operation_result(kind):
                name = f".sigil.effect.print.{position}"
                identifier = ASTNode(ASTType.IDENTIFIER, name, token=performed.token)
                binding = ASTNode(ASTType.VARIABLE_DECLARATION, ASTDeclaration(name, None), [performed])
                for item in (identifier, binding):
                    self._synthetic_node_types[id(item)] = kind
                    self._analysis["node_types"][id(item)] = kind
                if argument.type == ASTType.SPREAD_EXPRESSION:
                    printed_argument = ASTNode(
                        argument.type, argument.value, [identifier], argument.token, dict(argument.metadata)
                    )
                    self._synthetic_node_types[id(printed_argument)] = self._node_semantic_type(argument)
                    self._analysis["node_types"][id(printed_argument)] = self._node_semantic_type(argument)
                else:
                    printed_argument = identifier
                printed = ASTNode(
                    statement.type, statement.value, [printed_argument], statement.token, dict(statement.metadata)
                )
                self._synthetic_node_types[id(printed)] = self._node_semantic_type(statement)
                self._analysis["node_types"][id(printed)] = self._node_semantic_type(statement)
                staged = self._cps_normalize_statement(binding, position)
                return [*(staged or [binding]), printed]
        match_subject = self._cps_normalize_match_subject(statement, position)
        if match_subject is not None:
            return match_subject
        if (
            statement.type == ASTType.RETURN_STATEMENT
            and statement.children
            and statement.children[0].type == ASTType.PIPE_EXPRESSION
        ):
            expanded = self._cps_expand_pipe(statement.children[0])
            returned = ASTNode(ASTType.RETURN_STATEMENT, statement.value, [expanded], statement.token)
            return self._cps_normalize_statement(returned, position) or [returned]
        if (
            statement.type
            not in {
                ASTType.RETURN_STATEMENT,
                ASTType.VARIABLE_DECLARATION,
                ASTType.CONSTANT_DECLARATION,
                ASTType.ASSIGNMENT_EXPRESSION,
                ASTType.DESTRUCTURING_DECLARATION,
                ASTType.DESTRUCTURING_ASSIGNMENT,
                ASTType.PERFORM_EXPRESSION,
            }
            or not statement.children
        ):
            return None
        expression = (
            statement
            if statement.type == ASTType.PERFORM_EXPRESSION
            else statement.children[1]
            if statement.type == ASTType.ASSIGNMENT_EXPRESSION
            else statement.children[0]
        )
        receiver = expression.metadata.get("junction_receiver_expression")
        if (
            expression.type == ASTType.CLASS_MEMBER_ACCESS
            and isinstance(receiver, ASTNode)
            and not self._handle_computation_is_pure(receiver)
        ):
            kind = self._node_semantic_type(receiver)
            name = f".sigil.effect.receiver.{position}"
            binding = ASTNode(ASTType.VARIABLE_DECLARATION, ASTDeclaration(name, None), [receiver], receiver.token)
            self._synthetic_node_types[id(binding)] = kind
            self._analysis["node_types"][id(binding)] = kind
            staged = self._cps_normalize_statement(binding, f"{position}.receiver")
            if staged is None and self._cps_effectful_call(receiver) is not None:
                staged = [binding]
            if staged is not None:
                metadata = dict(expression.metadata)
                metadata.pop("junction_receiver_expression", None)
                metadata.pop("resolved_receiver_symbol", None)
                metadata.pop("scalar_temporary_receiver", None)
                member = ASTNode(expression.type, name, expression.children, expression.token, metadata)
                self._synthetic_node_types[id(member)] = self._node_semantic_type(expression)
                self._analysis["node_types"][id(member)] = self._node_semantic_type(expression)
                children = (
                    [statement.children[0], member]
                    if statement.type == ASTType.ASSIGNMENT_EXPRESSION
                    else [member, *statement.children[1:]]
                )
                rewritten = ASTNode(
                    statement.type, statement.value, children, statement.token, dict(statement.metadata)
                )
                self._synthetic_node_types[id(rewritten)] = self._node_semantic_type(statement)
                self._analysis["node_types"][id(rewritten)] = self._node_semantic_type(statement)
                normalized = self._cps_normalize_statement(rewritten, f"{position}.member")
                return [*staged, *(normalized or [rewritten])]
        if (
            statement.type in {ASTType.DESTRUCTURING_DECLARATION, ASTType.DESTRUCTURING_ASSIGNMENT}
            and expression.type == ASTType.MATCH_EXPRESSION
            and self._cps_embedded_conditional(expression)
        ):
            name = f".sigil.effect.match.destructure.{position}"
            reference = ASTNode(ASTType.IDENTIFIER, name, token=expression.token)
            binding = ASTNode(ASTType.VARIABLE_DECLARATION, ASTDeclaration(name, None), [expression], expression.token)
            for item in (reference, binding):
                self._synthetic_node_types[id(item)] = self._node_semantic_type(expression)
                self._analysis["node_types"][id(item)] = self._node_semantic_type(expression)
            staged = self._cps_normalize_statement(binding, f"{position}.match")
            if staged is not None:
                result = ASTNode(
                    statement.type,
                    statement.value,
                    [reference, statement.children[1]],
                    statement.token,
                    dict(statement.metadata),
                )
                return [*staged, result]
        if (
            statement.type in {ASTType.VARIABLE_DECLARATION, ASTType.CONSTANT_DECLARATION}
            and expression.type == ASTType.MATCH_EXPRESSION
            and isinstance(expression.value, ASTNode)
            and self._handle_computation_is_pure(expression.value)
            and self._cps_embedded_conditional(expression)
        ):
            return [statement]
        if (
            statement.type == ASTType.ASSIGNMENT_EXPRESSION
            and statement.children[0].type in {ASTType.IDENTIFIER, ASTType.CLASS_MEMBER_ACCESS}
            and expression.type == ASTType.MATCH_EXPRESSION
            and isinstance(expression.value, ASTNode)
            and self._handle_computation_is_pure(expression.value)
            and self._cps_embedded_conditional(expression)
        ):
            name = f".sigil.effect.match.assignment.{position}"
            reference = ASTNode(ASTType.IDENTIFIER, name, token=expression.token)
            binding = ASTNode(ASTType.VARIABLE_DECLARATION, ASTDeclaration(name, None), [expression], expression.token)
            for item in (reference, binding):
                self._synthetic_node_types[id(item)] = self._node_semantic_type(expression)
                self._analysis["node_types"][id(item)] = self._node_semantic_type(expression)
            assignment = ASTNode(
                statement.type,
                statement.value,
                [statement.children[0], reference],
                statement.token,
                dict(statement.metadata),
            )
            return [binding, assignment]
        if (
            statement.type
            in {
                ASTType.VARIABLE_DECLARATION,
                ASTType.CONSTANT_DECLARATION,
                ASTType.ASSIGNMENT_EXPRESSION,
                ASTType.RETURN_STATEMENT,
            }
            and expression.type == ASTType.LOGICAL_EXPRESSION
            and expression.value in {TokenKeyword.AND, TokenKeyword.OR}
            and len(expression.children) == 2
            and not self._handle_computation_is_pure(expression.children[0])
            and not self._handle_computation_is_pure(expression.children[1])
        ):
            left, right = expression.children
            name = f".sigil.effect.short.left.{position}"
            reference = ASTNode(ASTType.IDENTIFIER, name, token=left.token)
            binding = ASTNode(ASTType.VARIABLE_DECLARATION, ASTDeclaration(name, None), [left], left.token)
            for item in (reference, binding):
                self._synthetic_node_types[id(item)] = BOOL
                self._analysis["node_types"][id(item)] = BOOL
            staged = self._cps_normalize_statement(binding, f"{position}.left")
            if staged is None:
                return None
            logical = ASTNode(expression.type, expression.value, [reference, right], expression.token)
            self._synthetic_node_types[id(logical)] = BOOL
            self._analysis["node_types"][id(logical)] = BOOL
            children = (
                [statement.children[0], logical] if statement.type == ASTType.ASSIGNMENT_EXPRESSION else [logical]
            )
            rewritten = ASTNode(statement.type, statement.value, children, statement.token, dict(statement.metadata))
            self._synthetic_node_types[id(rewritten)] = self._node_semantic_type(statement)
            self._analysis["node_types"][id(rewritten)] = self._node_semantic_type(statement)
            normalized = self._cps_normalize_statement(rewritten, f"{position}.right")
            return [*staged, *normalized] if normalized is not None else None
        if (
            statement.type
            in {
                ASTType.VARIABLE_DECLARATION,
                ASTType.CONSTANT_DECLARATION,
                ASTType.ASSIGNMENT_EXPRESSION,
                ASTType.RETURN_STATEMENT,
            }
            and expression.type == ASTType.LOGICAL_EXPRESSION
            and expression.value in {TokenKeyword.AND, TokenKeyword.OR}
            and len(expression.children) == 2
            and self._handle_computation_is_pure(expression.children[0])
            and not self._handle_computation_is_pure(expression.children[1])
            and (statement.type != ASTType.ASSIGNMENT_EXPRESSION or statement.children[0].type == ASTType.IDENTIFIER)
        ):
            left, right = expression.children
            if statement.type != ASTType.RETURN_STATEMENT:
                # The right operand must still read an outer binding of the declared name.
                name = f".sigil.effect.short.value.{position}"
                temp = f".sigil.effect.short.{position}"
                identifier = ASTNode(ASTType.IDENTIFIER, name, token=statement.token)
                reference = ASTNode(ASTType.IDENTIFIER, temp, token=right.token)
                binding = ASTNode(ASTType.VARIABLE_DECLARATION, ASTDeclaration(name, None), [left], statement.token)
                staged = ASTNode(ASTType.VARIABLE_DECLARATION, ASTDeclaration(temp, None), [right], right.token)
                for node in (identifier, reference, binding, staged):
                    self._synthetic_node_types[id(node)] = BOOL
                    self._analysis["node_types"][id(node)] = BOOL
                evaluated = self._cps_normalize_statement(staged, f"{position}.short") or [staged]
                evaluated.append(ASTNode(ASTType.ASSIGNMENT_EXPRESSION, children=[identifier, reference]))
                taken = ASTNode(
                    ASTType.IF_STATEMENT, identifier, evaluated if expression.value == TokenKeyword.AND else []
                )
                other = ASTNode(
                    ASTType.ELSE_STATEMENT, children=[] if expression.value == TokenKeyword.AND else evaluated
                )
                rewritten = ASTNode(
                    statement.type,
                    statement.value,
                    [statement.children[0], identifier]
                    if statement.type == ASTType.ASSIGNMENT_EXPRESSION
                    else [identifier],
                    statement.token,
                    dict(statement.metadata),
                )
                self._synthetic_node_types[id(rewritten)] = self._node_semantic_type(statement)
                self._analysis["node_types"][id(rewritten)] = self._node_semantic_type(statement)
                return [binding, ASTNode(ASTType.CONDITIONAL_STATEMENT, children=[taken, other]), rewritten]
            returned = ASTNode(ASTType.RETURN_STATEMENT, children=[right], token=statement.token)
            evaluated = self._cps_normalize_statement(returned, f"{position}.short") or [returned]
            literal = ASTNode(ASTType.BOOLEAN_LITERAL, expression.value == TokenKeyword.OR, token=expression.token)
            self._synthetic_node_types[id(literal)] = BOOL
            self._analysis["node_types"][id(literal)] = BOOL
            skipped = [ASTNode(ASTType.RETURN_STATEMENT, children=[literal], token=statement.token)]
            taken = ASTNode(
                ASTType.IF_STATEMENT,
                left,
                evaluated if expression.value == TokenKeyword.AND else skipped,
                expression.token,
            )
            other = ASTNode(
                ASTType.ELSE_STATEMENT, children=skipped if expression.value == TokenKeyword.AND else evaluated
            )
            return [ASTNode(ASTType.CONDITIONAL_STATEMENT, children=[taken, other], token=statement.token)]
        if (
            (
                statement.type in {ASTType.DESTRUCTURING_DECLARATION, ASTType.DESTRUCTURING_ASSIGNMENT}
                or statement.type == ASTType.ASSIGNMENT_EXPRESSION
                and statement.children[0].type in {ASTType.IDENTIFIER, ASTType.CLASS_MEMBER_ACCESS}
            )
            and expression.type in {ASTType.COALESCE_EXPRESSION, ASTType.SAFE_MEMBER_EXPRESSION}
            and not self._handle_computation_is_pure(expression)
            and (expression.type == ASTType.COALESCE_EXPRESSION or self._cps_safe_perform(expression) is not None)
        ):
            name = f".sigil.effect.coalesce.assignment.{position}"
            reference = ASTNode(ASTType.IDENTIFIER, name, token=expression.token)
            binding = ASTNode(ASTType.VARIABLE_DECLARATION, ASTDeclaration(name, None), [expression], expression.token)
            for item in (reference, binding):
                self._synthetic_node_types[id(item)] = self._node_semantic_type(expression)
                self._analysis["node_types"][id(item)] = self._node_semantic_type(expression)
            staged = self._cps_normalize_statement(binding, position) or [binding]
            assignment = ASTNode(
                statement.type,
                statement.value,
                [statement.children[0], reference]
                if statement.type == ASTType.ASSIGNMENT_EXPRESSION
                else [reference, statement.children[1]],
                statement.token,
                dict(statement.metadata),
            )
            return [*staged, assignment]
        if (
            statement.type in {ASTType.VARIABLE_DECLARATION, ASTType.CONSTANT_DECLARATION, ASTType.RETURN_STATEMENT}
            and expression.type in {ASTType.COALESCE_EXPRESSION, ASTType.SAFE_MEMBER_EXPRESSION}
            and not self._handle_computation_is_pure(expression.children[0])
            and not (
                expression.type == ASTType.COALESCE_EXPRESSION
                and self._cps_safe_perform(expression.children[0]) is not None
                and statement.type == ASTType.RETURN_STATEMENT
            )
        ):
            left, fallback = expression.children
            name = f".sigil.effect.coalesce.left.{position}"
            reference = ASTNode(ASTType.IDENTIFIER, name, token=left.token)
            binding = ASTNode(ASTType.VARIABLE_DECLARATION, ASTDeclaration(name, None), [left], left.token)
            for item in (reference, binding):
                self._synthetic_node_types[id(item)] = self._node_semantic_type(left)
                self._analysis["node_types"][id(item)] = self._node_semantic_type(left)
            staged = (
                [binding]
                if self._cps_normalized_prefix(left) or self._cps_safe_perform(left) is not None
                else self._cps_normalize_statement(binding, f"{position}.left")
            )
            if staged is None:
                return None
            coalesce = ASTNode(
                expression.type, expression.value, [reference, fallback], expression.token, dict(expression.metadata)
            )
            rewritten = ASTNode(statement.type, statement.value, [coalesce], statement.token, dict(statement.metadata))
            for item, kind in (
                (coalesce, self._node_semantic_type(expression)),
                (rewritten, self._node_semantic_type(statement)),
            ):
                self._synthetic_node_types[id(item)] = kind
                self._analysis["node_types"][id(item)] = kind
            return [*staged, rewritten]
        staged_method = self._cps_normalize_method_defaults(statement, expression, position)
        if staged_method is not None:
            return staged_method
        mapped = self._cps_normalize_statement_value(statement, expression, position)
        if mapped is not None:
            return mapped
        if statement.type == ASTType.RETURN_STATEMENT and self._cps_effectful_call(expression) is not None:
            semantic_type = self._node_semantic_type(expression)
            name = f".sigil.effect.returned.{position}"
            identifier = ASTNode(ASTType.IDENTIFIER, name, token=expression.token)
            binding = ASTNode(ASTType.VARIABLE_DECLARATION, ASTDeclaration(name, None), [expression], expression.token)
            for item in (identifier, binding):
                self._synthetic_node_types[id(item)] = semantic_type
                self._analysis["node_types"][id(item)] = semantic_type
            return [binding, ASTNode(ASTType.RETURN_STATEMENT, children=[identifier], token=statement.token)]
        target = expression
        wrappers = []
        operands = self._cps_normalized_operands(target)
        while (
            operands is None
            and target.type in {ASTType.BINARY_EXPRESSION, ASTType.LOGICAL_EXPRESSION}
            and len(target.children) == 2
            and self._handle_computation_is_pure(target.children[1])
        ):
            wrappers.append(target)
            target = target.children[0]
            operands = self._cps_normalized_operands(target)
        if operands is None:
            return None
        prefixes, performed, suffix = operands
        direct = self._cps_normalized_prefix(performed)
        if (
            not self._cps_supported_operation_result(self._node_semantic_type(performed))
            or not direct
            and self._cps_normalized_operands(performed) is None
            and not self._cps_embedded_conditional(performed)
            or any(not self._handle_computation_is_pure(argument) for argument in suffix)
            or direct
            and not self._cps_embedded_conditional(performed)
            and any(not self._handle_computation_is_pure(argument) for argument in performed.children)
        ):
            return None
        bindings = []
        identifiers = []
        for index, prefix in enumerate(prefixes):
            spread = (
                prefix
                if target.type in {ASTType.LIST_LITERAL, ASTType.CALL_EXPRESSION, ASTType.RECORD_LITERAL}
                and prefix.type == ASTType.SPREAD_EXPRESSION
                else None
            )
            if spread is not None:
                if target.type == ASTType.LIST_LITERAL:
                    prefix = ASTNode(ASTType.LIST_LITERAL, children=[spread], token=spread.token)
                    self._synthetic_node_types[id(prefix)] = self._node_semantic_type(target)
                    self._analysis["node_types"][id(prefix)] = self._node_semantic_type(target)
                else:
                    prefix = spread.children[0]
            kind = self._node_semantic_type(prefix)
            name = f".sigil.effect.prefix.{position}.{index}"
            identifier = ASTNode(ASTType.IDENTIFIER, name, token=prefix.token)
            binding = ASTNode(ASTType.VARIABLE_DECLARATION, ASTDeclaration(name, None), [prefix], prefix.token)
            for item in (identifier, binding):
                self._synthetic_node_types[id(item)] = kind
                self._analysis["node_types"][id(item)] = kind
            if self._cps_normalized_prefix(prefix):
                bindings.append(binding)
            else:
                nested = self._cps_normalize_statement(binding, f"{position}.prefix.{index}")
                if nested is None:
                    return None
                bindings.extend(nested)
            if spread is not None:
                identifier = ASTNode(
                    ASTType.SPREAD_EXPRESSION, spread.value, [identifier], spread.token, dict(spread.metadata)
                )
                self._synthetic_node_types[id(identifier)] = kind
                self._analysis["node_types"][id(identifier)] = kind
            identifiers.append(identifier)
        resumed_name = f".sigil.effect.resumed.{position}"
        resumed = ASTNode(ASTType.IDENTIFIER, resumed_name, token=performed.token)
        suspended = ASTNode(
            ASTType.VARIABLE_DECLARATION, ASTDeclaration(resumed_name, None), [performed], performed.token
        )
        for item in (resumed, suspended):
            self._synthetic_node_types[id(item)] = self._node_semantic_type(performed)
            self._analysis["node_types"][id(item)] = self._node_semantic_type(performed)
        if direct:
            bindings.append(suspended)
        else:
            nested = self._cps_normalize_statement(suspended, f"{position}.resumed")
            if nested is None:
                return None
            bindings.extend(nested)
        if (
            target.type in {ASTType.LIST_LITERAL, ASTType.RECORD_LITERAL, ASTType.CALL_EXPRESSION}
            and (original_operand := target.children[len(prefixes)]).type == ASTType.SPREAD_EXPRESSION
        ):
            spread = ASTNode(
                original_operand.type,
                original_operand.value,
                [resumed],
                original_operand.token,
                dict(original_operand.metadata),
            )
            self._synthetic_node_types[id(spread)] = self._node_semantic_type(original_operand)
            self._analysis["node_types"][id(spread)] = self._node_semantic_type(original_operand)
            resumed = spread
        operands = [*identifiers, resumed, *suffix]
        metadata = dict(target.metadata)
        if target.type == ASTType.RECORD_LITERAL:
            metadata["cps_pure_record"] = True
            operands = [
                ASTNode(child.type, child.value, [operand], child.token, dict(child.metadata))
                if child.type in {ASTType.RECORD_FIELD, ASTType.NAMED_ARGUMENT}
                else operand
                for child, operand in zip(target.children, operands, strict=True)
            ]
        if target.type == ASTType.CALL_EXPRESSION and metadata.get("bound_arguments") is not None:
            bound = list(metadata["bound_arguments"])
            indices = metadata.get("bound_argument_source_indices", range(len(operands)))
            offset = 0
            for original, operand in zip(target.children, operands, strict=True):
                if original.type == ASTType.SPREAD_EXPRESSION:
                    offset += len(self._node_semantic_type(original).elements)
                else:
                    bound[indices[offset]] = operand
                    offset += 1
            metadata["bound_arguments"] = bound
            operands = [
                ASTNode(child.type, child.value, [operand], child.token, dict(child.metadata))
                if child.type == ASTType.NAMED_ARGUMENT
                else operand
                for child, operand in zip(target.children, operands, strict=True)
            ]
        returned_expression = ASTNode(
            target.type,
            target.value,
            operands,
            target.token,
            metadata,
        )
        self._synthetic_node_types[id(returned_expression)] = self._node_semantic_type(target)
        self._analysis["node_types"][id(returned_expression)] = self._node_semantic_type(target)
        for wrapper in reversed(wrappers):
            returned_expression = ASTNode(
                wrapper.type,
                wrapper.value,
                [returned_expression, wrapper.children[1]],
                wrapper.token,
                dict(wrapper.metadata),
            )
            self._synthetic_node_types[id(returned_expression)] = self._node_semantic_type(wrapper)
            self._analysis["node_types"][id(returned_expression)] = self._node_semantic_type(wrapper)
        rewritten = (
            returned_expression
            if statement.type == ASTType.PERFORM_EXPRESSION
            else ASTNode(
                statement.type,
                statement.value,
                [statement.children[0], returned_expression]
                if statement.type == ASTType.ASSIGNMENT_EXPRESSION
                else [returned_expression, statement.children[1]]
                if statement.type in {ASTType.DESTRUCTURING_DECLARATION, ASTType.DESTRUCTURING_ASSIGNMENT}
                else [returned_expression],
                statement.token,
                dict(statement.metadata),
            )
        )
        if statement.type not in {ASTType.RETURN_STATEMENT, ASTType.ASSIGNMENT_EXPRESSION, ASTType.PERFORM_EXPRESSION}:
            self._synthetic_node_types[id(rewritten)] = self._node_semantic_type(statement)
            self._analysis["node_types"][id(rewritten)] = self._node_semantic_type(statement)
        if statement.type == ASTType.RETURN_STATEMENT and self._cps_effectful_call(returned_expression) is not None:
            return [*bindings, *self._cps_normalize_statement(rewritten, f"{position}.call")]
        return [*bindings, rewritten]

    def _cps_normalize_match_subject(self, statement, position):
        match = (
            statement
            if statement.type == ASTType.MATCH_STATEMENT
            else statement.children[1]
            if statement.type == ASTType.ASSIGNMENT_EXPRESSION
            and len(statement.children) == 2
            and statement.children[0].type in {ASTType.IDENTIFIER, ASTType.CLASS_MEMBER_ACCESS}
            and statement.children[1].type == ASTType.MATCH_EXPRESSION
            else statement.children[0]
            if statement.type in {ASTType.RETURN_STATEMENT, ASTType.VARIABLE_DECLARATION, ASTType.CONSTANT_DECLARATION}
            and statement.children
            and statement.children[0].type == ASTType.MATCH_EXPRESSION
            else None
        )
        if (
            match is not None
            and isinstance(match.value, ASTNode)
            and match.value.type != ASTType.PERFORM_EXPRESSION
            and not self._handle_computation_is_pure(match.value)
        ):
            subject = match.value
            name = f".sigil.effect.match.subject.{position}"
            reference = ASTNode(ASTType.IDENTIFIER, name, token=subject.token)
            binding = ASTNode(ASTType.VARIABLE_DECLARATION, ASTDeclaration(name, None), [subject], subject.token)
            for item in (reference, binding):
                self._synthetic_node_types[id(item)] = self._node_semantic_type(subject)
                self._analysis["node_types"][id(item)] = self._node_semantic_type(subject)
            staged = self._cps_normalize_statement(binding, f"{position}.subject")
            if staged is not None:
                rewritten = ASTNode(match.type, reference, match.children, match.token, dict(match.metadata))
                self._synthetic_node_types[id(rewritten)] = self._node_semantic_type(match)
                self._analysis["node_types"][id(rewritten)] = self._node_semantic_type(match)
                if match is statement:
                    return [*staged, rewritten]
                children = (
                    [statement.children[0], rewritten]
                    if statement.type == ASTType.ASSIGNMENT_EXPRESSION
                    else [rewritten]
                )
                result = ASTNode(statement.type, statement.value, children, statement.token, dict(statement.metadata))
                self._synthetic_node_types[id(result)] = self._node_semantic_type(statement)
                self._analysis["node_types"][id(result)] = self._node_semantic_type(statement)
                if statement.type == ASTType.ASSIGNMENT_EXPRESSION:
                    normalized = self._cps_normalize_statement(result, f"{position}.match")
                    if normalized is not None:
                        return [*staged, *normalized]
                return [*staged, result]
        return None

    def _cps_normalize_block(self, statements, path=""):
        body = []
        changed = False
        for index, statement in enumerate(statements):
            position = f"{path}.{index}" if path else str(index)
            replacement = self._cps_normalize_result_catch(statement, position)
            if replacement is not None:
                body.extend(replacement)
                changed = True
                continue
            replacement = self._cps_normalize_statement(statement, position)
            if replacement is not None:
                body.extend(replacement)
                changed = True
                continue
            replacement = self._cps_normalize_control_statement(statement, position)
            if replacement is not None:
                body.extend(replacement)
                changed = True
                continue
            if statement.type == ASTType.CONDITIONAL_STATEMENT:
                arms = []
                needs_expansion = any(
                    arm.type == ASTType.ELSE_IF_STATEMENT
                    and isinstance(arm.value, ASTNode)
                    and arm.value.type != ASTType.PERFORM_EXPRESSION
                    and not self._handle_computation_is_pure(arm.value)
                    for arm in statement.children[1:]
                )
                expanded = self._cps_conditional_arms(statement) if needs_expansion else None
                arm_changed = expanded is not None
                for arm_index, arm in enumerate(expanded if arm_changed else statement.children):
                    statements_in_arm, normalized = self._cps_normalize_block(arm.children, f"{position}.{arm_index}")
                    arms.append(
                        ASTNode(arm.type, arm.value, statements_in_arm, arm.token, dict(arm.metadata))
                        if normalized
                        else arm
                    )
                    arm_changed |= normalized
                condition = arms[0].value if arms else None
                condition_bindings = None
                if isinstance(condition, ASTNode) and condition.type != ASTType.PERFORM_EXPRESSION:
                    name = f".sigil.effect.condition.{position}"
                    binding = ASTNode(ASTType.VARIABLE_DECLARATION, ASTDeclaration(name, None), [condition])
                    self._synthetic_node_types[id(binding)] = BOOL
                    self._analysis["node_types"][id(binding)] = BOOL
                    condition_bindings = self._cps_normalize_statement(binding, f"{position}.condition")
                    if condition_bindings is None and (
                        self._cps_effectful_call(condition) is not None
                        or self._cps_performed_expression(condition) is not None
                    ):
                        condition_bindings = [binding]
                    if condition_bindings is not None:
                        identifier = ASTNode(ASTType.IDENTIFIER, name, token=condition.token)
                        self._synthetic_node_types[id(identifier)] = BOOL
                        self._analysis["node_types"][id(identifier)] = BOOL
                        arm = arms[0]
                        arms[0] = ASTNode(arm.type, identifier, arm.children, arm.token, dict(arm.metadata))
                        arm_changed = True
                if arm_changed:
                    body.extend(condition_bindings or ())
                    body.append(
                        ASTNode(statement.type, statement.value, arms, statement.token, dict(statement.metadata))
                    )
                    changed = True
                    continue
            if statement.type in {ASTType.FOR_STATEMENT, ASTType.LOOP_STATEMENT}:
                start = len(statement.value) + 1 if statement.type == ASTType.FOR_STATEMENT else 0
                rewritten, normalized = self._cps_normalize_block(statement.children[start:], position)
                if (
                    statement.type == ASTType.LOOP_STATEMENT
                    and isinstance(statement.value, ASTNode)
                    and statement.value.type != ASTType.PERFORM_EXPRESSION
                    and not self._handle_computation_is_pure(statement.value)
                ):
                    name = f".sigil.effect.loop.condition.{position}"
                    binding = ASTNode(ASTType.VARIABLE_DECLARATION, ASTDeclaration(name, None), [statement.value])
                    self._synthetic_node_types[id(binding)] = BOOL
                    self._analysis["node_types"][id(binding)] = BOOL
                    staged = self._cps_normalize_statement(binding, f"{position}.condition")
                    if staged is not None:
                        identifier = ASTNode(ASTType.IDENTIFIER, name, token=statement.value.token)
                        self._synthetic_node_types[id(identifier)] = BOOL
                        self._analysis["node_types"][id(identifier)] = BOOL
                        taken = ASTNode(ASTType.IF_STATEMENT, identifier, rewritten)
                        skipped = ASTNode(ASTType.ELSE_STATEMENT, children=[ASTNode(ASTType.BREAK_STATEMENT)])
                        branch = ASTNode(ASTType.CONDITIONAL_STATEMENT, children=[taken, skipped])
                        body.append(ASTNode(ASTType.LOOP_STATEMENT, children=[*staged, branch], token=statement.token))
                        changed = True
                        continue
                if statement.type == ASTType.FOR_STATEMENT:
                    staged = self._cps_normalize_for_iterable(statement, rewritten, position, start)
                    if staged is not None:
                        body.extend(staged)
                        changed = True
                        continue
                if normalized:
                    body.append(
                        ASTNode(
                            statement.type,
                            statement.value,
                            [*statement.children[:start], *rewritten],
                            statement.token,
                            dict(statement.metadata),
                        )
                    )
                    changed = True
                    continue
            if statement.type == ASTType.TRY_STATEMENT:
                protected, normalized = self._cps_normalize_block(statement.value, position)
                if normalized:
                    rewritten = ASTNode(
                        statement.type, protected, statement.children, statement.token, dict(statement.metadata)
                    )
                    recovered = self._cps_normalize_result_catch(rewritten, position)
                    body.extend(recovered if recovered is not None else [rewritten])
                    changed = True
                    continue
            body.append(statement)
        if (
            len(body) > 1
            and body[-1].type == ASTType.TRY_STATEMENT
            and len(body[-1].children) == 1
            and body[-1].children[0].type == ASTType.FINALLY_CLAUSE
            and all(
                item.type in {ASTType.VARIABLE_DECLARATION, ASTType.CONSTANT_DECLARATION}
                and item.children
                and self._handle_computation_is_pure(item.children[0])
                and not any(child.type == ASTType.TRY_EXPRESSION for child in self._nodes(item))
                for item in body[:-1]
            )
        ):
            final = body[-1]
            body = [ASTNode(ASTType.TRY_STATEMENT, [*body[:-1], *final.value], final.children, final.token)]
            changed = True
        return body, changed

    def _emit_normalized_cps_entry(self, node, function, signature, argument_offset):
        existing_types = set(self._synthetic_node_types)
        previous_return_type = getattr(self, "_cps_normalizing_return_type", None)
        self._cps_normalizing_return_type = signature.returns
        try:
            body, changed = self._cps_normalize_block(node.children)
            if not changed:
                return False
            transformed = ASTNode(
                ASTType.FUNCTION_DECLARATION,
                node.value,
                body,
                node.token,
                {"cps_normalized": True},
            )
            if self._emit_sequence_cps_entry(transformed, function, signature, argument_offset):
                node.metadata["cps_normalized"] = True
                return True
        finally:
            self._cps_normalizing_return_type = previous_return_type
            for node_id in self._synthetic_node_types.keys() - existing_types:
                self._analysis["node_types"].pop(node_id, None)
                del self._synthetic_node_types[node_id]
        return False
