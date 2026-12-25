"""Semantic analysis of destructuring declarations."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from src.analyzer.comptime import UNKNOWN_INTEGER, merged_integer
from src.analyzer.conversions import COLLECTION_LITERALS, merges_keys
from src.analyzer.symbols import ClassSymbol, FunctionSymbol, RecordSymbol, VariableSymbol, linkable_codegen_name
from src.analyzer.open_types import close_type, is_open
from src.analyzer.types import (
    INT8,
    INT32,
    INT64,
    NONE,
    UNKNOWN,
    ClassType,
    CollectionType,
    EnumType,
    FunctionType,
    GenericType,
    OptionType,
    RecordType,
    SemanticType,
    TupleType,
)
from src.analyzer.schema import SemanticError, TypeMismatchError
from src.comptime.values import VALUE_TYPE
from src.lexer.token import TokenAnnotationTypes
from src.parser.schema import ASTDeclaration, ASTNode, ASTType

if TYPE_CHECKING:
    from src.analyzer.analyzer import SemanticAnalyzer


class DestructuringAnalyzerMixin:
    def _visit_SafeMemberExpression(self: Any, node: ASTNode) -> ASTNode:
        receiver, member = node.children
        self._safe_visit(receiver)
        self._read_as_option(receiver)
        receiver_type = self._node_type(receiver)
        if not isinstance(receiver_type, OptionType):
            self._require_known(receiver_type)
            self._raise_error("Receiver of ?. must be Option", node, TypeMismatchError, code="E0300")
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
            self._set_compile_time_integer(symbol, merged_integer(symbol.compile_time_integer, original))
        member_type = self._value_type(access)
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
                self._safe_visit(left)
                self._read_as_option(left)  # type: ignore[attr-defined]
                left_type = self._node_type(left)
                if not isinstance(left_type, OptionType):
                    try:
                        self._require_known(left_type)
                        self._raise_error("Left operand of ?? must be Option", current, TypeMismatchError, code="E0300")
                    except SemanticError as error:
                        if current is node:
                            raise
                        self._record_semantic_error(current, error)
                    right = current
                    break
                before = [symbol.compile_time_integer for symbol in variables]
                # A fallback need not pass the check of a refinement, so the result has the base type.
                payload = left_type.inner.wide or left_type.inner
                frames.append((current, payload, before, self._optional_constructor_fields()))
                setattr(self, "_expected_expression_type", payload)
                current = fallback
            else:
                self._declare_wide_literal(current, getattr(self, "_expected_expression_type"))
                right = self._safe_visit(current)
            for current, kind, before, fields in reversed(frames):
                if is_open(kind):
                    kind = close_type(kind, self._node_type(right))
                    self._close_literal(current.children[0], kind)
                setattr(self, "_expected_expression_type", kind)
                try:
                    wrapper = ASTNode(type=ASTType.TUPLE_LITERAL, children=[right], token=right.token)
                    spread = ASTNode(type=ASTType.SPREAD_EXPRESSION, children=[wrapper], token=right.token)
                    self._contextualize_spread_literals(spread, (kind,), 0)
                    self._validate_literal_range(kind, right, current)
                    self._merge_optional_constructor_fields(fields)
                    for symbol, original in zip(variables, before, strict=True):
                        self._set_compile_time_integer(symbol, merged_integer(symbol.compile_time_integer, original))
                    if not self._is_assignable(kind, self._node_type(right), right):
                        self._raise_error(
                            "Fallback type of ?? must match Option payload",
                            right,
                            TypeMismatchError,
                            code="E0300",
                            note=f"The Option payload is {kind}",
                        )
                    self._convert_storage(right, kind)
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
        if not isinstance(target_base, RecordType) or target_type.wide is not None:
            self._raise_error("Record rest requires a nominal record destination", rest, code="E0376")
        target = self._type_symbol(target_base)
        if not isinstance(target, RecordSymbol):
            self._raise_error("Record rest requires a nominal record destination", rest, code="E0376")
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
            self._raise_error(
                "Record rest destination must have exactly the remaining fields and types", rest, code="E0376"
            )
        rest.metadata["record_rest_fields"] = tuple(expected)
        self._record_type(rest, target_type)
        return target_type

    @staticmethod
    def _mark_direct_elements(value: ASTNode, patterns: list[ASTNode]) -> None:
        """Count the leading elements of a tuple literal that the patterns take out before any name can hold the tuple.

        These elements stay the objects that they are, instead of the frozen copies that a tuple keeps.
        """
        pending = [(value, patterns)]
        while pending:
            value, patterns = pending.pop()
            if value.type != ASTType.TUPLE_LITERAL:
                continue
            tuples: list[ASTNode] = []
            alternatives = list(patterns)
            for pattern in alternatives:
                if pattern.type in {ASTType.OR_PATTERN, ASTType.TYPE_PATTERN}:
                    alternatives += pattern.children
                elif pattern.type != ASTType.WILDCARD_PATTERN:
                    tuples.append(pattern)
            if any(pattern.type != ASTType.TUPLE_PATTERN for pattern in tuples):
                continue
            direct = len(value.children)
            for pattern in tuples:
                if pattern.children and pattern.children[-1].type == ASTType.REST_PATTERN:
                    if pattern.children[-1].value != "_":
                        direct = min(direct, len(pattern.children) - 1)
            for node in (value, *alternatives):
                node.metadata["direct_elements"] = direct
            for index, child in enumerate(value.children[:direct]):
                parts = [pattern.children[index] for pattern in tuples if index < len(pattern.children)]
                pending.append((child, [part for part in parts if part.type != ASTType.REST_PATTERN]))

    @staticmethod
    def _known_ordered_comparison(left, right, operator):
        if left is None or right is None or UNKNOWN_INTEGER in (left, right):
            return None
        op = getattr(operator, "value", operator)
        return {"<": left < right, "<=": left <= right, ">": left > right, ">=": left >= right}.get(op)

    def _visit_DestructuringDeclaration(self: SemanticAnalyzer, node: ASTNode) -> None:  # type: ignore[misc]
        try:
            self._declare_destructured(node)
        finally:
            for pattern in self._run_nodes([node.children[1]]):
                if pattern.type in {ASTType.IDENTIFIER_PATTERN, ASTType.REST_PATTERN}:
                    self._declare_failed(
                        str(pattern.value), UNKNOWN, is_mutable=not node.metadata.get("is_const", False)
                    )

    def _declare_destructured(self: SemanticAnalyzer, node: ASTNode) -> None:  # type: ignore[misc]
        value, pattern = node.children
        errors_before = len(self.diagnostics)
        value = self._safe_visit(value)
        node.children[0] = value
        if len(self.diagnostics) != errors_before:
            return
        if self._contains_unknown(self._node_type(value)):
            self._require_known_parts(value)
            self._raise_error("Inferred value has no concrete type (Unknown)", node, code="E0373")
        if self._node_type(value) == NONE:
            self._raise_error("Destructuring None requires a concrete type", node, code="E0373")
        self._validate_destructuring_literals(value, node)
        bindings: dict[str, tuple[SemanticType, ASTNode]] = {}
        self._destructuring_bindings(pattern, self._value_type(value), bindings)
        self._mark_direct_elements(value, [pattern])
        self._check_constructor_pattern_reads(pattern, value)
        constants = self._destructuring_constant_values(pattern, value)
        sources = self._destructuring_sources(pattern, value)
        self._reject_names_of_none(sources)
        for name, (binding_type, leaf) in bindings.items():
            if self.current_scope.contains_local(name):
                existing = self.current_scope.lookup(name)
                if not (isinstance(existing, FunctionSymbol) and existing.is_builtin):
                    self._raise_error(f"Variable '{name}' already declared in this scope", leaf, code="E0360")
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
                    pure=binding_type.pure,
                )
            symbol = VariableSymbol(
                name,
                binding_type,
                value=value.value if pattern.type == ASTType.IDENTIFIER_PATTERN else None,
                compile_time_integer=constants.get(name),
                is_mutable=not node.metadata.get("is_const", False),
                is_const=node.metadata.get("is_const", False),
                is_initialized=True,
            )
            if not self._function_return_types:
                symbol.codegen_name = linkable_codegen_name(getattr(self, "_module_namespace", None), name)
            self.current_scope.define(name, symbol)
            self._track_receiver_aliases([(symbol, source)])
        node.metadata["destructuring_names"] = tuple(bindings)

    @staticmethod
    def _hoist_resumed_patterns(statements: list[ASTNode], prefix: str = "") -> list[ASTNode]:
        """Bind resumed values before destructuring them, so a clause sees a plain resumed local."""
        hoisted: list[ASTNode] = []
        for position, statement in enumerate(statements):
            if statement.type == ASTType.CONDITIONAL_STATEMENT:
                for arm, branch in enumerate(statement.children):
                    branch.children = DestructuringAnalyzerMixin._hoist_resumed_patterns(
                        branch.children, f"{prefix}{position}.{arm}."
                    )
            if statement.type not in {ASTType.DESTRUCTURING_DECLARATION, ASTType.DESTRUCTURING_ASSIGNMENT}:
                hoisted.append(statement)
                continue
            source = statement.children[0]
            items = source.children if source.type == ASTType.TUPLE_LITERAL else [source]
            resumed = [index for index, item in enumerate(items) if item.type == ASTType.RESUME_EXPRESSION]
            if not resumed:
                hoisted.append(statement)
                continue
            # Hoist every item up to the last resume to keep left-to-right evaluation.
            references = []
            for index, item in enumerate(items[: resumed[-1] + 1]):
                name = f"resumed.{prefix}{position}.{index}"
                declaration = ASTDeclaration(name, TokenAnnotationTypes.NONE)
                hoisted.append(ASTNode(ASTType.VARIABLE_DECLARATION, declaration, [item], item.token))
                references.append(ASTNode(ASTType.IDENTIFIER, name, token=item.token))
            if source.type == ASTType.TUPLE_LITERAL:
                source.children = [*references, *items[resumed[-1] + 1 :]]
            else:
                statement.children[0] = references[0]
            hoisted.append(statement)
        return hoisted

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
        self._require_known(self._node_type(value))
        self._contextualize_assignment_literals(pattern, value)
        self._validate_destructuring_literals(value, node)
        bindings: dict[str, tuple[SemanticType, ASTNode]] = {}
        self._destructuring_bindings(pattern, self._value_type(value), bindings)
        self._mark_direct_elements(value, [pattern])
        self._check_constructor_pattern_reads(pattern, value)
        seen: set[int] = set()
        targets = []
        constants = self._destructuring_constant_values(pattern, value)
        literal_constants = self._destructuring_literal_values(pattern, value)
        for name, (value_type, leaf) in bindings.items():
            symbol = self.current_scope.lookup(name)
            if not isinstance(symbol, VariableSymbol):
                self._raise_error(f"Cannot assign to unresolved variable '{name}'", leaf, code="E0361")
            if id(symbol) in seen:
                self._raise_error(f"Assignment target '{name}' refers to the same binding twice", leaf, code="E0360")
            seen.add(id(symbol))
            self._reject_captured_assignment(name, leaf)
            if not symbol.is_mutable:
                self._raise_error(f"Cannot assign to constant variable '{name}'", leaf, code="E0366")
            if not symbol.is_initialized:
                self._raise_error(f"Cannot reassign uninitialized variable '{name}'", leaf, code="E0367")
            constant = literal_constants.get(name)
            narrowing = (
                symbol.type in {INT8, INT32, INT64} and value_type in {INT8, INT32, INT64} and constant is not None
            )
            if narrowing:
                self._validate_literal_range(symbol.type, leaf, node, integer_snapshot=(constant,))
            if not self._is_assignable(symbol.type, value_type, leaf) and not narrowing:
                self._raise_error(f"Cannot assign {value_type} to {symbol.type}", leaf, code="E0300")
            if merges_keys(symbol.type, value_type):
                self._reject_merged_keys(leaf, symbol.type, value_type)
            leaf.metadata["resolved_symbol"] = symbol
            targets.append((name, symbol))
        self._track_destructured_receivers(targets, pattern, value)
        for name, symbol in targets:
            symbol.reassigned = True
            self._note_replaced(symbol)
            self._set_compile_time_integer(symbol, constants.get(name))

    def _contextualize_assignment_literals(self: SemanticAnalyzer, pattern: ASTNode, value: ASTNode) -> None:  # type: ignore[misc]
        if pattern.type == ASTType.TUPLE_PATTERN and value.type == ASTType.TUPLE_LITERAL:
            for child, item in zip(pattern.children, value.children):
                self._contextualize_assignment_literals(child, item)
            self._record_type(value, TupleType(tuple(self._value_type(child) for child in value.children)))
            return
        if pattern.type == ASTType.IDENTIFIER_PATTERN:
            symbol = self.current_scope.lookup(str(pattern.value))
            if isinstance(symbol, VariableSymbol):
                self._placed_type(value, symbol.type)
        if pattern.type == ASTType.IDENTIFIER_PATTERN and value.type == ASTType.LIST_LITERAL and not value.children:
            symbol = self.current_scope.lookup(str(pattern.value))
            if isinstance(symbol, VariableSymbol) and isinstance(symbol.type, CollectionType):
                if symbol.type.name.startswith("list["):
                    self._record_type(value, symbol.type)
        elif pattern.type == ASTType.IDENTIFIER_PATTERN and value.type in COLLECTION_LITERALS:
            symbol = self.current_scope.lookup(str(pattern.value))
            if isinstance(symbol, VariableSymbol) and self._is_assignable(symbol.type, self._node_type(value), value):
                self._convert_storage(value, symbol.type)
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
        elif pattern.type == ASTType.IDENTIFIER_PATTERN:
            symbol = self.current_scope.lookup(str(pattern.value))
            if isinstance(symbol, VariableSymbol):
                self._widen_literals(value, symbol.type)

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
        if value.type == ASTType.COMPTIME_EXPRESSION:
            if VALUE_TYPE not in value.metadata:
                return self._unknown_integers(pattern, value)  # type: ignore[attr-defined]
            value = value.children[0]
        if pattern.type == ASTType.TUPLE_PATTERN and value.type == ASTType.TUPLE_LITERAL:
            for child, item in zip(pattern.children, value.children):
                constants.update(self._destructuring_constant_values(child, item))
        return constants

    def _validate_destructuring_literals(self: SemanticAnalyzer, value: ASTNode, node: ASTNode) -> None:  # type: ignore[misc]
        if value.type == ASTType.TUPLE_LITERAL:
            for child in value.children:
                self._validate_destructuring_literals(child, node)
        else:
            snapshot = (value.metadata["destructuring_integer"],) if "destructuring_integer" in value.metadata else None
            self._validate_literal_range(self._node_type(value), value, node, integer_snapshot=snapshot)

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
                self._raise_error(f"Pattern name '{name}' is bound more than once", pattern, code="E0360")
            bindings[name] = (subject_type, pattern)
            return
        # The rest of a refined tuple or record did not pass the check.
        subject_type = subject_type.wide or subject_type
        if pattern.type == ASTType.TUPLE_PATTERN:
            rest = bool(pattern.children and pattern.children[-1].type == ASTType.REST_PATTERN)
            prefix = len(pattern.children) - int(rest)
            if isinstance(subject_type, TupleType) and subject_type.variadic and rest and prefix == 0:
                self._destructuring_bindings(pattern.children[0], subject_type, bindings)
                return
            if isinstance(subject_type, TupleType) and subject_type.variadic and rest and prefix == 1:
                self._destructuring_bindings(pattern.children[0], subject_type.elements[0], bindings)
                self._destructuring_bindings(pattern.children[-1], OptionType(subject_type), bindings)
                return
            if (
                not isinstance(subject_type, TupleType)
                or subject_type.variadic
                or (len(subject_type.elements) < prefix if rest else len(subject_type.elements) != prefix)
            ):
                self._raise_error("Tuple pattern does not match subject tuple", pattern, code="E0376")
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
                actual = self._type_symbol(base)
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
                    self._raise_error("Class pattern does not match subject", pattern, code="E0376")
                    return
                seen = set()
                for field in pattern.children:
                    if field.type == ASTType.REST_PATTERN:
                        self._raise_error("Record rest requires a record subject", field, code="E0376")
                    name = str(field.value)
                    if name in seen:
                        self._raise_error(f"Class field '{name}' appears more than once", field, code="E0360")
                    seen.add(name)
                    attribute = self._find_attribute(record, name)
                    if attribute is None:
                        self._raise_error(f"Unknown class field '{name}'", field, code="E0362")
                        continue
                    self._validate_class_member_visibility(record, name, attribute, field, "attribute")
                    self._destructuring_bindings(
                        field.children[0], self._member_type(actual, subject_type, name), bindings
                    )
                return
            if not isinstance(record, RecordSymbol) or not isinstance(base, RecordType) or record.type != base:
                self._raise_error(
                    "Record pattern does not match subject",
                    pattern,
                    code="E0376",
                    help="Use `match`: the value may hold another variant"
                    if isinstance(subject_type, EnumType)
                    else None,
                )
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
                    self._raise_error(f"Record field '{name}' appears more than once", field, code="E0360")
                seen.add(name)
                attribute = record.fields.get(name)
                if attribute is None:
                    self._raise_error(
                        f"Unknown record field '{name}'",
                        field,
                        code="E0308",
                        note=f"Record '{record.name}' does not declare a field named '{name}'",
                        help="Use one of the record's declared fields",
                    )
                    continue
                self._destructuring_bindings(
                    field.children[0], self._substitute_type(attribute.type, substitutions), bindings
                )
            rest_type = self._record_rest_type(pattern, subject_type, record)
            if rest_type is not None:
                self._destructuring_bindings(pattern.children[-1], rest_type, bindings)
