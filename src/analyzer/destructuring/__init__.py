"""Semantic analysis of destructuring declarations."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from src.analyzer.symbols import ClassSymbol, FunctionSymbol, RecordSymbol, VariableSymbol, qualified_codegen_name
from src.analyzer.types import (
    INT8,
    INT32,
    INT64,
    NONE,
    ClassType,
    CollectionType,
    FunctionType,
    GenericType,
    JunctionType,
    OptionType,
    RecordType,
    SemanticType,
    TupleType,
    UnknownType,
)
from src.analyzer.schema import SemanticError, TypeMismatchError
from src.lexer.token import TokenAnnotationTypes, TokenKeyword, TokenOperator
from src.parser.schema import ASTNode, ASTType

if TYPE_CHECKING:
    from src.analyzer.analyzer import SemanticAnalyzer


class DestructuringAnalyzerMixin:
    def _visit_SafeMemberExpression(self: Any, node: ASTNode) -> ASTNode:
        receiver, member = node.children
        receiver_type = self._node_type(self._safe_visit(receiver))
        if not isinstance(receiver_type, OptionType):
            self._raise_error("Receiver of ?. must be Option", node, TypeMismatchError)
        access = ASTNode(
            type=ASTType.CLASS_MEMBER_ACCESS,
            value="$safe_receiver",
            children=[member],
            token=member.token,
            metadata={"receiver_type": receiver_type.inner},
        )
        variables = self._written_constant_symbols([member])
        before = [symbol.compile_time_integer for symbol in variables]
        constructor_fields = self._optional_constructor_fields()
        self._visit_ClassMemberAccess(access)
        self._merge_optional_constructor_fields(constructor_fields)
        for symbol, original in zip(variables, before, strict=True):
            if symbol.compile_time_integer != original:
                symbol.compile_time_integer = None
        member_type = self._node_type(access)
        node.metadata["safe_member_access"] = access
        self._record_type(node, member_type if isinstance(member_type, OptionType) else OptionType(member_type))
        return node

    def _visit_CoalesceExpression(self: SemanticAnalyzer, node: ASTNode) -> ASTNode:  # type: ignore[misc]
        # Descend the right spine in evaluation order, then check each fallback's type.
        previous = getattr(self, "_expected_expression_type")
        variables = self._written_constant_symbols([node.children[1]])
        frames = []
        current = node
        try:
            while current.type == ASTType.COALESCE_EXPRESSION:
                left, fallback = current.children
                left_type = self._node_type(self._safe_visit(left))
                if not isinstance(left_type, OptionType):
                    try:
                        self._raise_error("Left operand of ?? must be Option", current, TypeMismatchError)
                    except SemanticError as error:
                        if current is node:
                            raise
                        self._record_semantic_error(current, error)
                    right = current
                    break
                before = [symbol.compile_time_integer for symbol in variables]
                frames.append((current, left_type.inner, before, self._optional_constructor_fields()))
                setattr(self, "_expected_expression_type", left_type.inner)
                current = fallback
            else:
                right = self._safe_visit(current)
            for current, kind, before, fields in reversed(frames):
                setattr(self, "_expected_expression_type", kind)
                try:
                    wrapper = ASTNode(type=ASTType.TUPLE_LITERAL, children=[right], token=right.token)
                    spread = ASTNode(type=ASTType.SPREAD_EXPRESSION, children=[wrapper], token=right.token)
                    self._contextualize_spread_literals(spread, (kind,), 0)
                    self._validate_literal_range(kind, right, current)
                    self._merge_optional_constructor_fields(fields)
                    for symbol, original in zip(variables, before, strict=True):
                        if symbol.compile_time_integer != original:
                            symbol.compile_time_integer = None
                    if not self._is_assignable(kind, self._node_type(right), right):
                        self._raise_error("Fallback type of ?? must match Option payload", right, TypeMismatchError)
                    self._record_type(current, kind)
                except SemanticError as error:
                    if current is node:
                        raise
                    self._record_semantic_error(current, error)
                right = current
        finally:
            setattr(self, "_expected_expression_type", previous)
        return node

    def _optional_constructor_fields(self: Any) -> dict[str, set[str]]:
        names = ("_constructor_initialized_fields", "_constructor_assigned_fields", "_constructor_explicit_fields")
        return {name: set(value) for name in names if (value := getattr(self, name)) is not None}

    def _merge_optional_constructor_fields(self: Any, before: dict[str, set[str]]) -> None:
        for name, fields in before.items():
            setattr(self, name, fields & getattr(self, name))

    def _call_spread_items(self: SemanticAnalyzer, node: ASTNode) -> list[ASTNode]:  # type: ignore[misc]
        if "spread_items" not in node.metadata:
            source_type = self._node_type(node)
            if not isinstance(source_type, TupleType) or source_type.variadic:
                self._safe_visit(node)
                source_type = self._node_type(node)
                if not isinstance(source_type, TupleType) or source_type.variadic:
                    return []
            items = []
            for index, kind in enumerate(source_type.elements):
                item = ASTNode(
                    type=ASTType.SPREAD_EXPRESSION,
                    token=node.token,
                    metadata={"spread_index": index, "spread_source": node.children[0]},
                )
                source = node.children[0]
                if source.type == ASTType.TUPLE_LITERAL and "destructuring_integer" in source.children[index].metadata:
                    item.metadata["destructuring_integer"] = source.children[index].metadata["destructuring_integer"]
                self._record_type(item, kind)
                items.append(item)
            node.metadata["spread_items"] = items
        return node.metadata["spread_items"]

    def _record_rest_type(self: SemanticAnalyzer, pattern: ASTNode, subject_type: SemanticType, record: RecordSymbol):  # type: ignore[misc]
        rest = next((field for field in pattern.children if field.type == ASTType.REST_PATTERN), None)
        if rest is None or rest.value == "_":
            return None
        target_type = self._type_from_ast(rest.metadata["record_rest_type"])
        target_base = target_type.base if isinstance(target_type, GenericType) else target_type
        if not isinstance(target_base, RecordType):
            self._raise_error("Record rest requires a nominal record destination", rest)
        target = self.current_scope.lookup(target_base.name) or self._lookup_symbol_by_codegen_name(target_base.name)
        if not isinstance(target, RecordSymbol):
            self._raise_error("Record rest requires a nominal record destination", rest)
        source_bindings = (
            dict(zip(record.type_parameters, subject_type.arguments, strict=True))
            if isinstance(subject_type, GenericType)
            else {}
        )
        target_bindings = (
            dict(zip(target.type_parameters, target_type.arguments, strict=True))
            if isinstance(target_type, GenericType)
            else {}
        )
        selected = {str(field.value) for field in pattern.children if field.type == ASTType.MAP_ENTRY}
        expected = {
            name: self._substitute_type(field.type, source_bindings)
            for name, field in record.fields.items()
            if name not in selected
        }
        actual = {name: self._substitute_type(field.type, target_bindings) for name, field in target.fields.items()}
        if expected != actual:
            self._raise_error("Record rest destination must have exactly the remaining fields and types", rest)
        rest.metadata["record_rest_fields"] = tuple(expected)
        self._record_type(rest, target_type)
        return target_type

    @staticmethod
    def _known_ordered_comparison(left, right, operator):
        if left is None or right is None:
            return None
        op = getattr(operator, "value", operator)
        return {"<": left < right, "<=": left <= right, ">": left > right, ">=": left >= right}.get(op)

    def _visit_DestructuringDeclaration(self: SemanticAnalyzer, node: ASTNode) -> None:  # type: ignore[misc]
        value, pattern = node.children
        errors_before = len(self.diagnostics)
        value = self._safe_visit(value)
        node.children[0] = value
        if len(self.diagnostics) != errors_before:
            return
        if self._contains_unknown(self._node_type(value)):
            self._raise_error("Inferred value has no concrete type (Unknown)", node)
        if self._destructuring_has_void(self._node_type(value)):
            self._raise_error("Destructuring None requires a concrete type", node)
        self._validate_destructuring_literals(value, node)
        bindings: dict[str, tuple[SemanticType, ASTNode]] = {}
        self._destructuring_bindings(pattern, self._node_type(value), bindings)
        self._check_constructor_pattern_reads(pattern, value)
        constants = self._destructuring_constant_values(pattern, value)
        sources = self._destructuring_sources(pattern, value)
        for name, (binding_type, leaf) in bindings.items():
            if self.current_scope.contains_local(name):
                existing = self.current_scope.lookup(name)
                if not (isinstance(existing, FunctionSymbol) and existing.is_builtin):
                    self._raise_error(f"Variable '{name}' already declared in this scope", leaf)
        for name, (binding_type, leaf) in bindings.items():
            source = sources.get(name)
            source_binding = source.metadata.get("resolved_symbol") if source is not None else None
            if isinstance(binding_type, FunctionType) and (
                source is None or isinstance(source_binding, VariableSymbol) and source_binding.is_mutable
            ):
                binding_type = FunctionType(
                    binding_type.name,
                    binding_type.parameters,
                    binding_type.returns,
                    binding_type.parameter_names,
                    effects=binding_type.effects,
                )
            symbol = VariableSymbol(
                name,
                binding_type,
                value=value.value if pattern.type == ASTType.IDENTIFIER_PATTERN else None,
                compile_time_integer=constants.get(name),
                is_mutable=not node.metadata.get("is_const", False),
                is_initialized=True,
            )
            if not self._function_return_types:
                symbol.codegen_name = qualified_codegen_name(getattr(self, "_module_namespace", None), name)
            self.current_scope.define(name, symbol)
            self._track_receiver_aliases([(symbol, source)])
        node.metadata["destructuring_names"] = tuple(bindings)

    def _visit_DestructuringAssignment(self: SemanticAnalyzer, node: ASTNode) -> None:  # type: ignore[misc]
        value, pattern = node.children
        errors_before = len(self.diagnostics)
        previous_expected = getattr(self, "_expected_expression_type")
        self._expected_expression_type = self._destructuring_expected_type(pattern, value)
        try:
            value = self._safe_visit(value)
        finally:
            self._expected_expression_type = previous_expected
        node.children[0] = value
        if len(self.diagnostics) != errors_before:
            return
        self._contextualize_assignment_literals(pattern, value)
        self._validate_destructuring_literals(value, node)
        bindings: dict[str, tuple[SemanticType, ASTNode]] = {}
        self._destructuring_bindings(pattern, self._node_type(value), bindings)
        pending = [pattern]
        while pending:
            current = pending.pop()
            if current.metadata.get("class_pattern"):
                self._raise_error("Class patterns are not supported in destructuring assignment", current)
            pending.extend(current.children)
        seen: set[int] = set()
        targets = []
        constants = self._destructuring_constant_values(pattern, value)
        literal_constants = self._destructuring_literal_values(pattern, value)
        for name, (value_type, leaf) in bindings.items():
            symbol = self.current_scope.lookup(name)
            if not isinstance(symbol, VariableSymbol):
                self._raise_error(f"Cannot assign to unresolved variable '{name}'", leaf)
            if id(symbol) in seen:
                self._raise_error(f"Assignment target '{name}' refers to the same binding twice", leaf)
            seen.add(id(symbol))
            if not symbol.is_mutable:
                self._raise_error(f"Cannot assign to constant variable '{name}'", leaf)
            if not symbol.is_initialized:
                self._raise_error(f"Cannot reassign uninitialized variable '{name}'", leaf)
            constant = literal_constants.get(name)
            narrowing = (
                symbol.type in {INT8, INT32, INT64} and value_type in {INT8, INT32, INT64} and constant is not None
            )
            if narrowing:
                self._validate_literal_range(symbol.type, leaf, node, integer_snapshot=(constant,))
            if not self._is_assignable(symbol.type, value_type, leaf) and not narrowing:
                self._raise_error(f"Cannot assign {value_type} to {symbol.type}", leaf)
            leaf.metadata["resolved_symbol"] = symbol
            targets.append((name, symbol))
        self._track_destructured_receivers(targets, pattern, value)
        for name, symbol in targets:
            symbol.reassigned = True
            symbol.compile_time_integer = constants.get(name)

    def _contextualize_assignment_literals(self: SemanticAnalyzer, pattern: ASTNode, value: ASTNode) -> None:  # type: ignore[misc]
        if pattern.type == ASTType.TUPLE_PATTERN and value.type == ASTType.TUPLE_LITERAL:
            for child, item in zip(pattern.children, value.children):
                self._contextualize_assignment_literals(child, item)
            self._record_type(value, TupleType(tuple(self._node_type(child) for child in value.children)))
        elif pattern.type == ASTType.IDENTIFIER_PATTERN and value.type == ASTType.LIST_LITERAL and not value.children:
            symbol = self.current_scope.lookup(str(pattern.value))
            if isinstance(symbol, VariableSymbol) and isinstance(symbol.type, CollectionType):
                if symbol.type.name.startswith("list["):
                    self._record_type(value, symbol.type)
        elif pattern.type == ASTType.IDENTIFIER_PATTERN and (
            value.type == ASTType.INTEGER_LITERAL
            or value.type == ASTType.UNARY_EXPRESSION
            and len(value.children) == 1
            and value.children[0].type == ASTType.INTEGER_LITERAL
        ):
            symbol = self.current_scope.lookup(str(pattern.value))
            if isinstance(symbol, VariableSymbol) and symbol.type == INT64:
                self._record_type(value, INT64)
                if value.type == ASTType.UNARY_EXPRESSION:
                    self._record_type(value.children[0], INT64)

    def _destructuring_literal_values(self: SemanticAnalyzer, pattern: ASTNode, value: ASTNode) -> dict[str, int]:  # type: ignore[misc]
        if pattern.type == ASTType.IDENTIFIER_PATTERN:

            def immutable_expression(expression: ASTNode) -> bool:
                if expression.type == ASTType.INTEGER_LITERAL:
                    return True
                if expression.type == ASTType.IDENTIFIER:
                    symbol = self.current_scope.lookup(str(expression.value))
                    return isinstance(symbol, VariableSymbol) and not symbol.is_mutable
                return expression.type in {ASTType.UNARY_EXPRESSION, ASTType.BINARY_EXPRESSION} and all(
                    immutable_expression(child) for child in expression.children
                )

            number = self._constant_integer(value) if immutable_expression(value) else None
            return {str(pattern.value): number} if number is not None else {}
        if pattern.type == ASTType.TUPLE_PATTERN and value.type == ASTType.TUPLE_LITERAL:
            return {
                name: number
                for child, item in zip(pattern.children, value.children)
                for name, number in self._destructuring_literal_values(child, item).items()
            }
        return {}

    def _destructuring_constant_values(self: SemanticAnalyzer, pattern: ASTNode, value: ASTNode) -> dict[str, int]:  # type: ignore[misc]
        if pattern.type == ASTType.IDENTIFIER_PATTERN:
            number = (
                value.metadata.get("destructuring_integer")
                if "destructuring_integer" in value.metadata
                else self._constant_integer(value)
            )
            return {str(pattern.value): number} if number is not None else {}
        constants: dict[str, int] = {}
        if pattern.type == ASTType.TUPLE_PATTERN and value.type == ASTType.TUPLE_LITERAL:
            for child, item in zip(pattern.children, value.children):
                constants.update(self._destructuring_constant_values(child, item))
        return constants

    def _predeclare_junction_result(self: SemanticAnalyzer, node: ASTNode, seen: set[str]) -> bool | None:  # type: ignore[misc]
        if node.type == ASTType.JUNCTION_LITERAL:
            return True
        if node.type == ASTType.TERNARY_EXPRESSION:
            branches = [self._predeclare_junction_result(child, seen.copy()) for child in node.children[1:]]
            return branches[0] if branches[0] == branches[1] else None
        if node.type == ASTType.IDENTIFIER:
            return self._predeclare_junction_alias(node, seen)
        if node.type == ASTType.CALL_EXPRESSION:
            symbol = self.current_scope.lookup(str(node.value))
            if (
                isinstance(symbol, FunctionSymbol)
                and isinstance(symbol.type, FunctionType)
                and isinstance(symbol.type.returns, JunctionType)
            ):
                return True
            for entry in self._ast.get("body", []):
                declaration = self._decorated_declaration(entry)
                if declaration.type != ASTType.FUNCTION_DECLARATION or declaration.value.name != node.value:
                    continue
                result = declaration.value.return_type_node
                if result is not None and result.type == ASTType.JUNCTION_TYPE:
                    return True
                parameters = declaration.value.params
                position = 0
                arguments = []
                uncertain = False
                for child in node.children:
                    source = child.children[0] if child.type == ASTType.SPREAD_EXPRESSION else None
                    visited_names: set[str] = set()
                    while (
                        source is not None
                        and source.type == ASTType.IDENTIFIER
                        and str(source.value) not in visited_names
                    ):
                        visited_names.add(str(source.value))
                        declaration_node = next(
                            (
                                item
                                for item in self._ast.get("body", [])
                                if item.type in {ASTType.VARIABLE_DECLARATION, ASTType.CONSTANT_DECLARATION}
                                and item.value.name == source.value
                                and item.children
                            ),
                            None,
                        )
                        source = declaration_node.children[0] if declaration_node is not None else None
                    if child.type == ASTType.NAMED_ARGUMENT:
                        parameter = next((item for item in parameters if item.name == child.value), None)
                        arguments.append((child.children[0], parameter))
                    elif source is not None and source.type == ASTType.TUPLE_LITERAL:
                        for item in source.children:
                            parameter = parameters[position] if position < len(parameters) else None
                            arguments.append((item, parameter))
                            position += 1
                    elif source is not None and source.type == ASTType.CALL_EXPRESSION:
                        called = next(
                            (
                                self._decorated_declaration(entry)
                                for entry in self._ast.get("body", [])
                                if self._decorated_declaration(entry).type == ASTType.FUNCTION_DECLARATION
                                and self._decorated_declaration(entry).value.name == source.value
                            ),
                            None,
                        )
                        result_type = called.value.return_type_node if called is not None else None
                        if result_type is not None and result_type.type == ASTType.GENERIC_TYPE:
                            for item in result_type.children:
                                parameter = parameters[position] if position < len(parameters) else None
                                if (
                                    item.type == ASTType.JUNCTION_TYPE
                                    and parameter is not None
                                    and (
                                        parameter.declared_type is None
                                        or parameter.declared_type.type != ASTType.JUNCTION_TYPE
                                    )
                                ):
                                    return True
                                position += 1
                        else:
                            uncertain = True
                    elif child.type == ASTType.SPREAD_EXPRESSION:
                        uncertain = True
                    else:
                        parameter = parameters[position] if position < len(parameters) else None
                        arguments.append((child, parameter))
                        position += 1
                for argument, parameter in arguments:
                    if parameter is None:
                        continue
                    annotation = parameter.declared_type
                    if annotation is not None and annotation.type == ASTType.JUNCTION_TYPE:
                        continue
                    junction = self._predeclare_junction_result(argument, seen)
                    if junction is True:
                        return True
                    if junction is None:
                        uncertain = True
                return None if uncertain else False
            if isinstance(symbol, FunctionSymbol) and isinstance(symbol.type, FunctionType):
                signature = symbol.type
                position = 0
                uncertain = isinstance(signature.returns, UnknownType)
                for child in node.children:
                    if child.type == ASTType.SPREAD_EXPRESSION:
                        uncertain = True
                        continue
                    if child.type == ASTType.NAMED_ARGUMENT:
                        try:
                            index = signature.parameter_names.index(str(child.value))
                        except ValueError:
                            uncertain = True
                            continue
                        argument = child.children[0]
                    else:
                        index = position
                        position += 1
                        argument = child
                    if index >= len(signature.parameters):
                        uncertain = True
                        continue
                    if isinstance(signature.parameters[index], JunctionType):
                        continue
                    junction = self._predeclare_junction_result(argument, seen)
                    if junction is True:
                        return True
                    if junction is None:
                        uncertain = True
                return None if uncertain else False
            return None
        if node.type in {ASTType.LOGICAL_EXPRESSION, ASTType.BINARY_EXPRESSION, ASTType.UNARY_EXPRESSION}:
            results = [self._predeclare_junction_result(child, seen) for child in node.children]
            return True if True in results else None if None in results else False
        if node.type == ASTType.CLASS_MEMBER_ACCESS:
            receiver_name = str(node.value)
            visited_receivers: set[str] = set()
            initializer = None
            while receiver_name not in visited_receivers:
                visited_receivers.add(receiver_name)
                receiver = next(
                    (
                        declaration
                        for declaration in self._ast.get("body", [])
                        if declaration.type in {ASTType.VARIABLE_DECLARATION, ASTType.CONSTANT_DECLARATION}
                        and declaration.value.name == receiver_name
                    ),
                    None,
                )
                if receiver is None or not receiver.children:
                    break
                initializer = receiver.children[0]
                if initializer.type != ASTType.IDENTIFIER:
                    break
                receiver_name = str(initializer.value)
            if initializer is not None and node.children:
                member = node.children[0]
                if initializer.type == ASTType.CALL_EXPRESSION and member.type == ASTType.CALL_EXPRESSION:
                    owner = self.current_scope.lookup(str(initializer.value))
                    if isinstance(owner, ClassSymbol) and owner.declaration is not None:
                        for method in owner.declaration.children:
                            if method.type == ASTType.CLASS_METHOD and method.value.fn.name == member.value:
                                function = method.value.fn
                                result = function.return_type_node
                                if result is not None and result.type == ASTType.JUNCTION_TYPE:
                                    return True
                                if function.return_type == TokenAnnotationTypes.BOOL:
                                    parameters = function.params[1:]
                                    if len(member.children) > len(parameters):
                                        return None
                                    results = []
                                    for argument, parameter in zip(member.children, parameters):
                                        if argument.type in {ASTType.SPREAD_EXPRESSION, ASTType.NAMED_ARGUMENT}:
                                            return None
                                        if parameter.declared_type is not None and (
                                            parameter.declared_type.type == ASTType.JUNCTION_TYPE
                                        ):
                                            continue
                                        results.append(self._predeclare_junction_result(argument, seen))
                                    return True if True in results else None if None in results else False
            return None
        return False

    def _predeclare_destructuring_constants(self: SemanticAnalyzer, pattern: ASTNode, value: ASTNode) -> dict[str, int]:  # type: ignore[misc]
        if value.type == ASTType.LAMBDA_EXPRESSION:
            return {}
        if value.type == ASTType.MATCH_EXPRESSION:
            self._predeclare_match_constants(value)
            return {}
        if (
            value.type == ASTType.LOGICAL_EXPRESSION
            and value.value in {TokenKeyword.AND, TokenKeyword.OR}
            and value.children[0].type == ASTType.BOOLEAN_LITERAL
        ):
            has_junction = self._predeclare_junction_result(value.children[1], set())
            left = str(value.children[0].value).lower()
            short_circuits = (
                value.value == TokenKeyword.AND and left == "false" or value.value == TokenKeyword.OR and left == "true"
            )
            if has_junction is False and short_circuits:
                return {}
            if has_junction is None and short_circuits:
                short_circuit_before = self._top_level_compile_time_values.copy()
                self._predeclare_destructuring_constants(ASTNode(type=ASTType.WILDCARD_PATTERN), value.children[1])
                after = self._top_level_compile_time_values
                changed = {
                    name
                    for name in short_circuit_before.keys() | after.keys()
                    if short_circuit_before.get(name) != after.get(name)
                }
                self._top_level_compile_time_values.clear()
                self._top_level_compile_time_values.update(
                    {name: number for name, number in short_circuit_before.items() if name not in changed}
                )
                self._predeclare_unknown_names.update(changed)
                return {}
        if value.type in {ASTType.COALESCE_EXPRESSION, ASTType.SAFE_MEMBER_EXPRESSION}:
            wildcard = ASTNode(type=ASTType.WILDCARD_PATTERN)
            snapshots = []
            while value.type in {ASTType.COALESCE_EXPRESSION, ASTType.SAFE_MEMBER_EXPRESSION}:
                left, value = value.children
                self._predeclare_destructuring_constants(wildcard, left)
                snapshots.append((self._top_level_compile_time_values.copy(), self._predeclare_unknown_names.copy()))
            self._predeclare_destructuring_constants(wildcard, value)
            for conditional_before, before_unknown in reversed(snapshots):
                after = self._top_level_compile_time_values
                changed = {
                    name
                    for name in conditional_before.keys() | after.keys()
                    if conditional_before.get(name) != after.get(name)
                }
                after.clear()
                after.update({name: number for name, number in conditional_before.items() if name not in changed})
                self._predeclare_unknown_names.update(before_unknown | changed)
            return {}
        if value.type == ASTType.CHAINED_COMPARISON_EXPRESSION:
            previous = None
            continuation: bool | None = True
            for index, child in enumerate(value.children):
                if continuation is False:
                    break
                before = self._top_level_compile_time_values.copy() if continuation is None else None
                self._predeclare_destructuring_constants(ASTNode(type=ASTType.WILDCARD_PATTERN), child)
                current = self._constant_integer(child)
                if before is not None:
                    merged = {
                        name: number
                        for name, number in before.items()
                        if self._top_level_compile_time_values.get(name) == number
                    }
                    self._top_level_compile_time_values.clear()
                    self._top_level_compile_time_values.update(merged)
                if index:
                    result = self._known_ordered_comparison(previous, current, value.value[index - 1])
                    continuation = (
                        False if result is False else None if continuation is None or result is None else True
                    )
                previous = current
            return {}
        if value.type == ASTType.TERNARY_EXPRESSION:
            self._predeclare_destructuring_constants(ASTNode(type=ASTType.WILDCARD_PATTERN), value.children[0])
            if value.children[0].type == ASTType.BOOLEAN_LITERAL:
                selected = 1 if str(value.children[0].value).lower() == "true" else 2
                self._predeclare_destructuring_constants(
                    ASTNode(type=ASTType.WILDCARD_PATTERN), value.children[selected]
                )
            else:
                before = self._top_level_compile_time_values.copy()
                self._predeclare_destructuring_constants(ASTNode(type=ASTType.WILDCARD_PATTERN), value.children[1])
                after_true = self._top_level_compile_time_values.copy()
                self._top_level_compile_time_values.clear()
                self._top_level_compile_time_values.update(before)
                self._predeclare_destructuring_constants(ASTNode(type=ASTType.WILDCARD_PATTERN), value.children[2])
                merged = {
                    name: number
                    for name, number in after_true.items()
                    if self._top_level_compile_time_values.get(name) == number
                }
                self._top_level_compile_time_values.clear()
                self._top_level_compile_time_values.update(merged)
            return {}
        if value.type == ASTType.TUPLE_LITERAL:
            constants: dict[str, int] = {}
            patterns = pattern.children if pattern.type == ASTType.TUPLE_PATTERN else ()
            for index, item in enumerate(value.children):
                child = patterns[index] if index < len(patterns) else ASTNode(type=ASTType.WILDCARD_PATTERN)
                constants.update(self._predeclare_destructuring_constants(child, item))
            return constants
        if (
            value.type == ASTType.UNARY_EXPRESSION
            and value.value in {TokenOperator.INCREMENT, TokenOperator.DECREMENT}
            and value.children[0].type == ASTType.IDENTIFIER
        ):
            target = value.children[0]
            previous_integer = self._constant_integer(target)
            value.metadata["predeclare_postfix"] = previous_integer
            name = str(target.value)
            symbol = self.current_scope.lookup(name)
            aliases = (
                [alias for alias, candidate in self.current_scope.symbols.items() if candidate is symbol]
                if symbol is not None
                else [name]
            )
            for alias in aliases:
                if previous_integer is None:
                    self._top_level_compile_time_values.pop(alias, None)
                    self._predeclare_unknown_names.add(alias)
                else:
                    self._top_level_compile_time_values[alias] = previous_integer + (
                        1 if value.value == TokenOperator.INCREMENT else -1
                    )
                    self._predeclare_unknown_names.discard(alias)
            return (
                {str(pattern.value): previous_integer}
                if pattern.type == ASTType.IDENTIFIER_PATTERN and previous_integer is not None
                else {}
            )
        operand_integers = []
        for child in value.children:
            self._predeclare_destructuring_constants(ASTNode(type=ASTType.WILDCARD_PATTERN), child)
            if value.type == ASTType.BINARY_EXPRESSION:
                operand_integers.append(self._constant_integer(child))
        if len(operand_integers) == 2:
            value.metadata["predeclare_operand_integers"] = tuple(operand_integers)
        if value.type == ASTType.ASSIGNMENT_EXPRESSION and len(value.children) == 2:
            target, right = value.children
            if target.type == ASTType.IDENTIFIER:
                number = self._constant_integer(right) if value.token and value.token.value in {"=", ":="} else None
                name = str(target.value)
                symbol = self.current_scope.lookup(name)
                aliases = (
                    [alias for alias, candidate in self.current_scope.symbols.items() if candidate is symbol]
                    if symbol is not None
                    else [name]
                )
                for alias in aliases:
                    self._top_level_compile_time_values.pop(alias, None)
                    if number is not None:
                        self._top_level_compile_time_values[alias] = number
                        self._predeclare_unknown_names.discard(alias)
                    else:
                        self._predeclare_unknown_names.add(alias)
        if pattern.type == ASTType.IDENTIFIER_PATTERN and value.type == ASTType.IDENTIFIER:
            name = str(value.value)
            if name in self._top_level_compile_time_values:
                return {str(pattern.value): self._top_level_compile_time_values[name]}
        return self._destructuring_constant_values(pattern, value)

    def _validate_destructuring_literals(self: SemanticAnalyzer, value: ASTNode, node: ASTNode) -> None:  # type: ignore[misc]
        if value.type == ASTType.TUPLE_LITERAL:
            for child in value.children:
                self._validate_destructuring_literals(child, node)
        else:
            snapshot = (value.metadata["destructuring_integer"],) if "destructuring_integer" in value.metadata else None
            self._validate_literal_range(self._node_type(value), value, node, integer_snapshot=snapshot)

    @staticmethod
    def _destructuring_has_void(semantic_type: SemanticType) -> bool:
        return semantic_type == NONE or (
            isinstance(semantic_type, TupleType)
            and any(DestructuringAnalyzerMixin._destructuring_has_void(item) for item in semantic_type.elements)
        )

    def _destructuring_bindings(  # type: ignore[misc]
        self: SemanticAnalyzer,
        pattern: ASTNode,
        subject_type: SemanticType,
        bindings: dict[str, tuple[SemanticType, ASTNode]],
    ) -> None:
        self._record_type(pattern, subject_type)
        if pattern.type == ASTType.WILDCARD_PATTERN or pattern.value == "_":
            return
        if pattern.type in {ASTType.IDENTIFIER_PATTERN, ASTType.REST_PATTERN}:
            name = str(pattern.value)
            if name in bindings:
                self._raise_error(f"Pattern name '{name}' is bound more than once", pattern)
            bindings[name] = (subject_type, pattern)
            return
        if pattern.type == ASTType.TUPLE_PATTERN:
            rest = bool(pattern.children and pattern.children[-1].type == ASTType.REST_PATTERN)
            prefix = len(pattern.children) - int(rest)
            if isinstance(subject_type, TupleType) and subject_type.variadic and rest and prefix == 1:
                self._destructuring_bindings(pattern.children[0], subject_type.elements[0], bindings)
                self._destructuring_bindings(pattern.children[-1], OptionType(subject_type), bindings)
                return
            if (
                not isinstance(subject_type, TupleType)
                or subject_type.variadic
                or (len(subject_type.elements) < prefix if rest else len(subject_type.elements) != prefix)
            ):
                self._raise_error("Tuple pattern does not match subject tuple", pattern)
                return
            for child, child_type in zip(pattern.children[:prefix], subject_type.elements[:prefix], strict=True):
                self._destructuring_bindings(child, child_type, bindings)
            if rest:
                self._destructuring_bindings(pattern.children[-1], TupleType(subject_type.elements[prefix:]), bindings)
            return
        if pattern.type == ASTType.STRUCT_PATTERN:
            pattern.metadata.pop("class_pattern", None)
            record = self.current_scope.lookup(str(pattern.value))
            base = subject_type.base if isinstance(subject_type, GenericType) else subject_type
            if isinstance(record, ClassSymbol) and isinstance(base, ClassType):
                pattern.metadata["class_pattern"] = True
                actual = self.current_scope.lookup(base.name) or self._lookup_symbol_by_codegen_name(base.name)
                pending = [actual] if isinstance(actual, ClassSymbol) else []
                seen_classes: set[int] = set()
                compatible = False
                while pending:
                    current = pending.pop()
                    if id(current) in seen_classes:
                        continue
                    seen_classes.add(id(current))
                    if current is record or (
                        record.codegen_name is not None and current.codegen_name == record.codegen_name
                    ):
                        compatible = True
                        break
                    pending.extend(current.base_symbols.values())
                if not compatible or not isinstance(actual, ClassSymbol):
                    self._raise_error("Class pattern does not match subject", pattern)
                    return
                seen = set()
                for field in pattern.children:
                    if field.type == ASTType.REST_PATTERN:
                        self._raise_error("Record rest requires a record subject", field)
                    name = str(field.value)
                    if name in seen:
                        self._raise_error(f"Class field '{name}' appears more than once", field)
                    seen.add(name)
                    attribute = self._find_attribute(record, name)
                    if attribute is None:
                        self._raise_error(f"Unknown class field '{name}'", field)
                        continue
                    self._validate_class_member_visibility(record, name, attribute, field, "attribute")
                    self._destructuring_bindings(
                        field.children[0], self._member_type(actual, subject_type, name), bindings
                    )
                return
            if not isinstance(record, RecordSymbol) or not isinstance(base, RecordType) or record.type != base:
                self._raise_error("Record pattern does not match subject", pattern)
                return
            substitutions = (
                dict(zip(record.type_parameters, subject_type.arguments, strict=True))
                if isinstance(subject_type, GenericType)
                else {}
            )
            seen = set()
            for field in pattern.children:
                if field.type == ASTType.REST_PATTERN:
                    continue
                name = str(field.value)
                if name in seen:
                    self._raise_error(f"Record field '{name}' appears more than once", field)
                seen.add(name)
                attribute = record.fields.get(name)
                if attribute is None:
                    self._raise_error(f"Unknown record field '{name}'", field)
                    continue
                self._destructuring_bindings(
                    field.children[0], self._substitute_type(attribute.type, substitutions), bindings
                )
            rest_type = self._record_rest_type(pattern, subject_type, record)
            if rest_type is not None:
                self._destructuring_bindings(pattern.children[-1], rest_type, bindings)
