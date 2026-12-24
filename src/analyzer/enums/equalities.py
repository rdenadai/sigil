"""Variants that build one type of a generic enum, and what a match arm for one says of the type parameters.

In `IntLit { value: int64 } -> Expr[int64]`, the variant fixes the parameter of the enum. When the subject of a match is
an `Expr[T]`, the arm of `IntLit` runs only where `T` is `int64`. The analyzer puts `int64` in the place of `T` for the
time of that arm. A specialization with another `T` leaves the arm out.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from src.analyzer.base import AnalyzerBase
from src.analyzer.open_literals import without_call_parameters
from src.analyzer.open_types import is_open
from src.analyzer.schema import SemanticError, TypeMismatchError
from src.analyzer.symbols import EnumSymbol, FunctionSymbol, RecordSymbol, SymbolTable
from src.analyzer.type_parts import component_types
from src.analyzer.type_system.resolution import TypeParameterScope, spelled
from src.analyzer.types import EnumType, SemanticType, TypeParameterType, UnknownType
from src.parser.schema import ASTNode, ASTType


def _names_parameter(kind: SemanticType, names: Any) -> bool:
    return any(isinstance(part, TypeParameterType) and part.name in names for part in component_types(kind))


class EqualityAnalyzerMixin(AnalyzerBase):
    """Declares the result types of variants, and checks each match arm under its own equalities."""

    # Declarations.

    def _resolve_result_types(self: Any) -> None:
        for node in self._ast.get("body", []):
            if node.type == ASTType.RECORD_DECLARATION and node.metadata.get("result_type") is not None:
                variant = self.current_scope.lookup(node.value)
                if isinstance(variant, RecordSymbol):
                    try:
                        variant.fixed_arguments = self._result_arguments(variant, node.metadata["result_type"], node)
                    except SemanticError as error:
                        self.diagnostics.append(error)

    def _result_arguments(self: Any, variant: RecordSymbol, result: ASTNode, node: ASTNode) -> dict[str, SemanticType]:
        """Return the type arguments that a result type gives, without those that stay the parameter of the enum."""
        enum = variant.enum
        assert isinstance(enum, EnumSymbol)
        whole = f"{enum.name}[{', '.join(enum.type_parameters)}]" if enum.type_parameters else enum.name
        if not enum.type_parameters:
            self._raise_error(
                f"Variant '{variant.name}' has a result type, and enum '{enum.name}' has no type parameters",
                node,
                code="E0435",
                help="Remove the `->` and the type after it",
            )
        if result.type != ASTType.GENERIC_TYPE or str(result.value) != enum.name:
            self._raise_error(
                f"Variant '{variant.name}' must build its own enum",
                node,
                code="E0435",
                help=f"Write `-> {whole}` with a type in the place of a parameter",
            )
        self._push_type_parameters(enum.type_parameters, enum.type_parameter_bounds)
        try:
            kind = self._type_from_ast(result)
        finally:
            self._pop_type_parameters()
        fixed: dict[str, SemanticType] = {}
        for name, argument in zip(enum.type_parameters, kind.arguments, strict=True):
            if argument == TypeParameterType(name):
                continue
            if _names_parameter(argument, enum.type_parameters):
                self._raise_error(
                    f"The result type of '{variant.name}' has {argument} in the place of {name}",
                    node,
                    code="E0435",
                    note="An argument of a result type is a type without type parameters, or the parameter of its place",
                    help=f"Write a concrete type, or `{name}`",
                )
            fixed[name] = argument
        return fixed

    def _reject_hidden_parameters(self, variant: RecordSymbol) -> None:
        """Reject a field whose type no value tells: `Hidden { value: T } -> Expr[int64]` forgets its `T`."""
        for field in variant.fields.values():
            for name in variant.fixed_arguments:
                if _names_parameter(field.type, (name,)):
                    self._raise_error(
                        f"Field '{field.name}' of '{variant.name}' uses {name}, which its result type leaves out",
                        variant.declaration,
                        code="E0435",
                        note=f"The type of such a value does not say what {name} is, so no match could read the field",
                        help=f"Use {variant.fixed_arguments[name]} in the field, or {name} in the result type",
                    )

    # Construction.

    def _fix_variant_arguments(self, variant: RecordSymbol, bindings: dict[str, SemanticType], node: ASTNode) -> None:
        """Give a literal the type arguments that its variant fixes, which written ones must repeat."""
        assert variant.enum is not None
        if any(bindings.get(name, kind) != kind for name, kind in variant.fixed_arguments.items()):
            written = tuple(bindings[name] for name in variant.type_parameters)
            self._reject_other_result(variant, node, variant.enum.applied(written))
        bindings.update(variant.fixed_arguments)

    def _reject_other_result(self, variant: RecordSymbol, node: ASTNode, expected: SemanticType) -> None:
        self._raise_error(
            f"{variant.name} builds {self._variant_result(variant)}, expected {expected}",
            node,
            TypeMismatchError,
            code="E0300",
        )

    @staticmethod
    def _variant_result(variant: RecordSymbol) -> SemanticType:
        assert variant.enum is not None
        return variant.applied(
            {name: variant.fixed_arguments.get(name, TypeParameterType(name)) for name in variant.type_parameters}
        )

    # Patterns.

    def _add_equalities(self: Any, subject: EnumType, name: str, pattern: ASTNode) -> None:
        """Note what a variant says of the type parameters in its subject, or report that it never matches."""
        found = subject.symbol.equalities(name, subject.arguments)
        if found is None:
            variant = subject.symbol.variants[name]
            try:
                self._raise_error(
                    f"{name} builds {self._variant_result(variant)}, so it never matches a value of {subject}",
                    pattern,
                    TypeMismatchError,
                    code="E0321",
                    help="Remove the pattern: the match needs no arm for this variant",
                )
            except SemanticError as error:
                self.diagnostics.append(error)  # The rest of the arm can have errors of its own.
        elif self._pattern_equalities is not None:
            shared = {parameter for owner in self._class_stack for parameter in owner.type_parameters}
            for parameter, kind in found.items():
                if parameter in shared:
                    pattern.metadata["class_equality"] = parameter, kind
                else:
                    self._pattern_equalities[parameter] = kind

    def _analyze_arm_pattern(
        self: Any, pattern: ASTNode, subject: SemanticType
    ) -> tuple[dict[str, SemanticType], dict[str, SemanticType]]:
        """Return the bindings of the pattern of an arm, and the equalities that hold in the arm."""
        self._pattern_equalities = {}
        try:
            bindings = self._analyze_pattern(pattern, subject)
            equalities = self._pattern_equalities
        finally:
            self._pattern_equalities = None
        if equalities:
            bindings = {name: self._substitute_type(kind, equalities) for name, kind in bindings.items()}
        return bindings, equalities

    # Arms.

    @contextmanager
    def _under_equalities(self: Any, equalities: dict[str, SemanticType]) -> Iterator[None]:
        """Put each type in the place of its type parameter, in all that an arm can see, for the time of the arm."""
        if not equalities:
            yield
            return

        def applied(kind: Any) -> Any:
            return self._substitute_type(kind, equalities) if isinstance(kind, SemanticType) else kind

        replaced = []
        for symbol in self._visible_symbols():
            hidden = symbol.type_parameters if isinstance(symbol, FunctionSymbol) else ()
            if _names_parameter(symbol.type, equalities.keys() - set(hidden)):
                old, symbol.type = symbol.type, applied(symbol.type)
                replaced.append((symbol, old, symbol.type))
        names = ("_expected_expression_type", "_function_return_types", "_yield_contexts", "_effect_clauses")
        saved = {name: getattr(self, name) for name in names}
        self._expected_expression_type = applied(self._expected_expression_type)
        self._function_return_types = [*map(applied, self._function_return_types)]
        self._yield_contexts = [*map(applied, self._yield_contexts)]
        self._effect_clauses = [(applied(value), applied(result)) for value, result in self._effect_clauses]
        written: dict[str, Any] = TypeParameterScope((), ())
        for name, kind in equalities.items():
            if self._lookup_type_parameter(spelled(name)) == TypeParameterType(name):
                written[spelled(name)] = kind
        self._type_parameters.append(written)
        try:
            yield
        finally:
            self._type_parameters.pop()
            for name, value in saved.items():
                setattr(self, name, value)
            for symbol, old, new in replaced:
                if symbol.type is new:  # The arm can give an open type, as that of `[]`, which stays.
                    symbol.type = old

    def _visible_symbols(self) -> Iterator[Any]:
        """Yield the symbols of the functions around this place; no other symbol can have their type parameters."""
        scope: SymbolTable | None = self.current_scope
        while scope is not None and scope.enclosing_scope is not None:
            yield from scope.symbols.values()
            scope = scope.enclosing_scope

    def _expected_of_arms(self, match: ASTNode, equalities: dict[str, SemanticType]) -> SemanticType | None:
        """Return the type that a match must have in an arm, or None while its place leaves some of it open."""
        expected = self._expected_expression_type
        if expected is None and (declared := match.metadata.get("declared_type")) is not None:
            expected = self._substitute_type(declared, equalities)  # type: ignore[attr-defined]
        if expected is None or is_open(without_call_parameters(expected)) or self._contains_unknown(expected):
            return None
        return expected

    def _visit_arm_value(self: Any, match: ASTNode, arm: ASTNode) -> ASTNode:
        """Visit the value of an arm; one with equalities is checked while they hold."""
        value, equalities = arm.children[-1], arm.metadata["equalities"]
        checked = equalities and match.type == ASTType.MATCH_EXPRESSION
        expected = self._expected_of_arms(match, equalities) if checked else None
        if expected is None:
            return self._safe_visit(value)
        result = self._visit_expecting(value, expected)
        self._check_arm_value(result, expected)
        return result

    def _check_arm_value(self: Any, value: ASTNode, expected: SemanticType) -> None:
        if isinstance(self._node_type(value), UnknownType):
            return
        self._contextualize_literal(value, expected)
        actual = self._placed_type(value, expected)
        if self._is_assignable(expected, actual, value):
            self._convert_storage(value, expected)
            return
        try:
            self._raise_error(
                f"This arm gives {actual}, and the match has the type {expected} here",
                value,
                TypeMismatchError,
                code="E0300",
            )
        except SemanticError as error:
            self._record_semantic_error(value, error)

    def _reject_class_equality(self, node: ASTNode, kinds: list[SemanticType]) -> None:
        """Explain arms with different types that need a type parameter of a class to be one type."""
        pending = [arm.children[0] for arm in node.children]
        while pending:
            pattern = pending.pop()
            pending.extend(pattern.children)
            name, kind = pattern.metadata.get("class_equality", (None, None))
            if name is None or len(set(kinds)) == 1 or not any(_names_parameter(item, (name,)) for item in kinds):
                continue
            self._raise_error(
                f"The arms of this match have different types: {', '.join(map(str, dict.fromkeys(kinds)))}",
                node,
                TypeMismatchError,
                code="E0373",
                note=f"{pattern.value} needs {name} to be {kind}, and a match knows that only for a type parameter of "
                "a function, not for one of a class",
                help="Move the match to a function with its own type parameter, and call it from the class",
            )

    def _type_unjoined_arms(self: Any, node: ASTNode, kinds: list[SemanticType]) -> None:
        """Type a match whose arms have equalities: each gives the expected type, or all give the same one."""
        expected = self._expected_of_arms(node, {})
        if expected is not None:
            for arm in node.children:
                if not arm.metadata.get("equalities"):
                    self._check_arm_value(arm.children[-1], expected)
            self._record_type(node, expected)
            return
        known = [kind for kind in kinds if not isinstance(kind, UnknownType)]
        different = [str(kind) for kind in dict.fromkeys(known)]
        if len(different) > 1:
            self._raise_error(
                f"The arms of this match have different types: {', '.join(different)}",
                node,
                TypeMismatchError,
                code="E0373",
                note="Each arm knows more about the type parameters than the match does, so the arms are not joined",
                help="Give the match a type, as in `let value: T = match ...`, or return it",
            )
        self._record_type(node, known[0] if known else kinds[0])


__all__ = ["EqualityAnalyzerMixin"]
