"""Variants that build one type of a generic enum, and what a match arm for one says of the type parameters.

In `IntLit { value: int64 } -> Expr[int64]`, the variant fixes the parameter of the enum. When the subject of a match is
an `Expr[T]`, the arm of `IntLit` runs only where `T` is `int64`. The analyzer puts `int64` in the place of `T` for the
time of that arm. A specialization with another `T` leaves the arm out.

`src/analyzer/type_equations.py` solves the equations between the two types.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from src.analyzer.base import AnalyzerBase
from src.analyzer.open_literals import without_call_parameters
from src.analyzer.open_types import is_open
from src.analyzer.schema import SemanticError, TypeMismatchError
from src.analyzer.symbols import EnumSymbol, FunctionSymbol, RecordSymbol, SymbolTable, source_names
from src.analyzer.type_equations import is_ambiguous
from src.analyzer.type_parts import component_types
from src.analyzer.type_system.bounds import protocol_base
from src.analyzer.type_system.resolution import TypeParameterScope, spelled
from src.analyzer.types import EnumType, FunctionType, PartType, SemanticType, TypeParameterType, UnionType, UnknownType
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
                        variant.result_arguments = self._result_arguments(variant, node.metadata["result_type"], node)
                    except SemanticError as error:
                        self.diagnostics.append(error)

    def _result_arguments(
        self: Any, variant: RecordSymbol, result: ASTNode, node: ASTNode
    ) -> tuple[SemanticType, ...] | None:
        """Return the type arguments of a result type; None when it is the enum with its own parameters."""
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
        for part in component_types(kind):
            if isinstance(part, SemanticType) and is_ambiguous(part) and _names_parameter(part, enum.type_parameters):
                shown = "a function type" if isinstance(part, FunctionType) else part
                self._raise_error(
                    f"The result type of '{variant.name}' has {shown}, which does not say what its type parameters are",
                    node,
                    code="E0435",
                    note=f"Two different types can give the same {str(shown).removeprefix('a ')}",
                    help="Use a list, a tuple, a record or another type that holds its parts at fixed places",
                )
        return kind.arguments if kind.arguments != tuple(map(TypeParameterType, enum.type_parameters)) else None

    def _reject_hidden_parameters(self, variant: RecordSymbol) -> None:
        """Reject a field whose type no value tells: `Hidden { value: T } -> Expr[int64]` forgets its `T`."""
        if variant.result_arguments is None:
            return
        for field in variant.fields.values():
            for name, instead in zip(variant.type_parameters, variant.result_arguments, strict=True):
                if _names_parameter(field.type, (name,)) and not any(
                    _names_parameter(kind, (name,)) for kind in variant.result_arguments
                ):
                    self._raise_error(
                        f"Field '{field.name}' of '{variant.name}' uses {name}, which its result type leaves out",
                        variant.declaration,
                        code="E0435",
                        note=f"The type of such a value does not say what {name} is, so no match could read the field",
                        help=f"Use {instead} in the field, or {name} in the result type",
                    )

    # Construction.

    def _solve_written_arguments(self, variant: RecordSymbol, bindings: dict[str, SemanticType], node: ASTNode) -> None:
        """Replace the type arguments written for the enum of a literal with those of its variant."""
        if not bindings or variant.result_arguments is None:
            return
        assert variant.enum is not None
        written = tuple(bindings[name] for name in variant.type_parameters)
        solution = variant.solve(written)
        if solution is None or solution.equalities:  # A literal cannot decide what a type parameter around it is.
            self._reject_other_result(variant, node, variant.enum.applied(written))
        assert solution is not None
        bindings.clear()
        bindings.update(solution.parameters)

    def _fill_unused_arguments(self, variant: RecordSymbol, bindings: dict[str, SemanticType]) -> None:
        """Give a parameter that the variant does not use the type at its place, as every stage does."""
        if variant.result_arguments is not None:
            for name, kind in zip(variant.type_parameters, variant.result_arguments, strict=True):
                if not any(_names_parameter(argument, (name,)) for argument in variant.result_arguments):
                    bindings[name] = self._substitute_type(kind, bindings)  # type: ignore[attr-defined]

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
        return variant.enum.applied(variant.results())

    # Patterns.

    # What the patterns of the current arm say so far of the type parameters around it; None outside a match arm.
    _pattern_equalities: dict[str, SemanticType] | None = None
    # The pairs of types that the variants in those patterns need to be the same; None once they are known.
    _pattern_needs: tuple | None = None
    # The type that the current arm matches.
    _pattern_subject: SemanticType | None = None
    # The parts of unknown types that those patterns name, and those that the arms around this place know.
    _pattern_parts: frozenset[str] = frozenset()
    _known_parts: frozenset[str] = frozenset()
    # The bound of each part of an unknown type that an arm has named.
    _part_bounds: dict[str, SemanticType] = {}

    def _type_parameter_bound(self: Any, name: str) -> Any:
        bound = protocol_base(self._part_bounds.get(name))
        if bound is None:
            return super()._type_parameter_bound(name)  # type: ignore[misc]
        return self._protocol_symbol(bound.name)

    def _type_parameter_bound_type(self: Any, name: str) -> SemanticType | None:
        return self._part_bounds.get(name) or super()._type_parameter_bound_type(name)  # type: ignore[misc]

    def _pattern_type(self: Any, written: ASTNode, subject: SemanticType) -> SemanticType:
        """Return the type written in a pattern, with what the arm knows in the place of a type parameter.

        The type that the whole arm matches keeps its type parameters, so the type of a pattern for it does too.
        """
        kind = self._type_from_ast(written)
        if self._pattern_equalities and subject is not self._pattern_subject:
            return self._substitute_type(kind, self._pattern_equalities)
        return kind

    def _variant_type(self: Any, subject: EnumType, name: str, pattern: ASTNode) -> SemanticType:
        """Return the record type of the variant that a pattern selects, and note what it says of the subject.

        A variant that the subject never has is an error.
        """
        variant = subject.symbol.variants[name]
        shared = {parameter for owner in self._class_stack for parameter in owner.type_parameters}
        solution = variant.solve(subject.arguments, shared)
        if solution is None:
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
            return subject.variant(name)
        if self._pattern_equalities is None and (solution.equalities or solution.parts):
            self._raise_error(
                f"{name} builds {self._variant_result(variant)}, and only the arm of a match can select it in {subject}",
                pattern,
                code="E0435",
                help="Bind the whole value here, and match on it",
            )
        for parameter, kind in solution.equalities.items():
            if parameter in shared:
                pattern.metadata["class_equality"] = parameter, kind
            else:
                for known, value in self._pattern_equalities.items():
                    self._pattern_equalities[known] = self._substitute_type(value, {parameter: kind})
                self._pattern_equalities[parameter] = kind
        if self._pattern_needs is not None:
            self._pattern_needs += tuple(pair for pair in solution.needs if pair[0] != pair[1])
        bounds = dict(zip(variant.type_parameters, variant.type_parameter_bounds, strict=False))
        self._pattern_parts |= solution.parts.keys()
        for part, parameter in solution.parts.items():
            if bounds.get(parameter) is not None:
                bound = self._substitute_type(self._bound_type(bounds[parameter]), solution.parameters)
                self._part_bounds = {**self._part_bounds, part: bound}
        return subject.variant(name)

    @contextmanager
    def _equalities_of_alternatives(self: Any) -> Iterator[Any]:
        """Keep what each alternative of an OR pattern says apart; after them, only what all of them say holds."""
        before, needed = self._pattern_equalities, self._pattern_needs
        said: list[dict[str, SemanticType]] = []
        needs: list[tuple] = []

        @contextmanager
        def separate(alternative: ASTNode) -> Iterator[None]:
            self._pattern_equalities = None if before is None else before.copy()
            self._pattern_needs = None if needed is None else ()
            yield
            said.append(self._pattern_equalities)
            if needed is not None:
                alternative.metadata["needs"] = self._pattern_needs
                needs.append(self._pattern_needs)

        yield separate
        if before is not None:
            self._pattern_equalities = {
                name: kind for name, kind in said[0].items() if all(other.get(name) == kind for other in said)
            }
        if needed is not None:
            self._pattern_needs = (*needed, needs) if all(needs) else needed

    def _analyze_pattern(self: Any, pattern: ASTNode, subject_type: SemanticType) -> dict[str, SemanticType]:
        if self._pattern_needs is None:
            return super()._analyze_pattern(pattern, subject_type)  # type: ignore[misc]
        try:
            return super()._analyze_pattern(pattern, subject_type)  # type: ignore[misc]
        except SemanticError:
            return {}  # The second search reports it, if what a later part of the pattern says does not solve it.

    def _analyze_arm_pattern(self: Any, arm: ASTNode, subject: SemanticType) -> dict[str, SemanticType]:
        """Return the bindings of the pattern of an arm, and note the equalities that hold in the arm.

        An equality holds in the whole pattern, also before the variant that gives it. So a first search collects the
        equalities, and a second one checks the pattern under them.
        """
        pattern = arm.children[0]
        self._pattern_equalities, self._pattern_subject, self._pattern_parts = {}, subject, frozenset()
        try:
            if self._depends_on_type_parameter(subject):
                self._pattern_needs = ()
                reported, failed = len(self.diagnostics), self._error_nodes.copy()
                self._analyze_pattern(pattern, subject)
                del self.diagnostics[reported:]
                self._error_nodes = failed
                arm.metadata["needs"], self._pattern_needs = self._pattern_needs, None
            bindings = self._analyze_pattern(pattern, subject)
            equalities = self._pattern_equalities
        finally:
            self._pattern_equalities = self._pattern_needs = self._pattern_subject = None
        arm.metadata["equalities"], arm.metadata["parts"] = equalities, self._pattern_parts
        if equalities:
            bindings = {name: self._substitute_type(kind, equalities) for name, kind in bindings.items()}
        return bindings

    def _check_specialized_body(
        self: Any, declaration: ASTNode, bindings: dict[str, SemanticType], call_node: ASTNode
    ) -> list[tuple[ASTNode, dict[str, SemanticType]]]:
        """Leave out the calls with a part of an unknown type, which can have parts without an end.

        A call with known type arguments follows them to the last one.
        """
        called = super()._check_specialized_body(declaration, bindings, call_node)  # type: ignore[misc]
        return [
            (target, given)
            for target, given in called
            if not any(isinstance(part, PartType) for kind in given.values() for part in component_types(kind))
        ]

    # Arms.

    @contextmanager
    def _under_equalities(self: Any, arm: ASTNode) -> Iterator[None]:
        """Put each type in the place of its type parameter, in all that an arm can see, for the time of the arm."""
        equalities, parts = arm.metadata["equalities"], arm.metadata["parts"]
        if not equalities and not parts:
            yield
            return

        def applied(kind: Any) -> Any:
            return self._substitute_type(kind, equalities) if isinstance(kind, SemanticType) else kind

        around, parts_around = self._known_equalities, self._known_parts
        self._known_parts |= parts
        self._known_equalities = {name: applied(kind) for name, kind in around.items()} | equalities
        reported = len(self.diagnostics)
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
        except SemanticError as error:
            self._explain_equalities(error)
            raise
        finally:
            for found in self.diagnostics[reported:]:
                self._explain_equalities(found)
            self._known_equalities, self._known_parts = around, parts_around
            self._type_parameters.pop()
            for name, value in saved.items():
                setattr(self, name, value)
            for symbol, old, new in replaced:
                if symbol.type is new:  # The arm can give an open type, as that of `[]`, which stays.
                    symbol.type = old
        for symbol in self._visible_symbols(self.current_scope.enclosing_scope):
            try:
                self._reject_escaping_part(arm.children[-1], f"'{symbol.name}'", symbol.type)
            except SemanticError as error:
                self.diagnostics.append(error)
                symbol.type = UnknownType("part")

    # Each type parameter that the arms around this place replace, with its type.
    _known_equalities: dict[str, SemanticType] = {}

    def _explain_equalities(self, error: SemanticError) -> None:
        """Say in the note of a type error which types of its text are those of a type parameter here."""
        if not isinstance(error, TypeMismatchError) or "In this arm" in (error.note or ""):
            return
        known = [
            f"{spelled(name)} is {kind}" for name, kind in self._known_equalities.items() if str(kind) in error.message
        ]
        if known:
            error.note = source_names(". ".join(filter(None, (error.note, f"In this arm {' and '.join(known)}"))))

    def _reject_escaping_part(self: Any, node: ASTNode | None, name: str, kind: SemanticType) -> None:
        """Reject a type that has a meaning only in the arm that has just ended."""
        for part in component_types(kind):
            if isinstance(part, PartType) and part.name not in self._known_parts:
                self._raise_error(
                    f"The type of {name} would be {kind}, and only the arm knows {part}",
                    node,
                    TypeMismatchError,
                    code="E0373",
                    help="Give it a type without this part, or use it only in the arm",
                )

    def _visible_symbols(self, scope: SymbolTable | None = None) -> Iterator[Any]:
        """Yield the symbols of the functions around this place; no other symbol can have their type parameters."""
        scope = scope or self.current_scope
        while scope is not None and scope.enclosing_scope is not None:
            yield from scope.symbols.values()
            scope = scope.enclosing_scope

    def _expected_of_arms(self, match: ASTNode, equalities: dict[str, SemanticType]) -> SemanticType | None:
        """Return the type that a match must have in an arm.

        None stands for a place that leaves some of it open, and for one whose type names no type parameter: the arms
        cannot say more about that type, so they are joined as those of any other match.
        """
        # Only a match that is itself the value of a place has this type, not one that is an operand there.
        declared = match.metadata.get("declared_type")
        if declared is None or not self._contains_type_parameter(declared):  # type: ignore[attr-defined]
            return None
        expected = self._substitute_type(declared, equalities)  # type: ignore[attr-defined]
        if is_open(without_call_parameters(expected)) or self._contains_unknown(expected):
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

    @staticmethod
    def _unions(kind: SemanticType) -> set[object]:
        return {part for part in component_types(kind) if isinstance(part, UnionType)}

    def _type_unjoined_arms(self: Any, node: ASTNode, kinds: list[SemanticType]) -> None:
        """Type a match whose arms have equalities: each gives the expected type, or all give the same one."""
        expected = self._expected_of_arms(node, {})
        if expected is not None:
            for arm in node.children:
                if not arm.metadata.get("equalities"):
                    self._check_arm_value(arm.children[-1], expected)
            self._record_type(node, expected)
            return
        known = [kind for kind in kinds if not isinstance(kind, UnknownType) and not is_open(kind)]
        different = [str(kind) for kind in dict.fromkeys(known)]
        if len(different) > 1:
            # Arms such as `Ok(1)` and `Err('a')` have a common type, but the only one of int64 and T is a new union.
            values = [arm.children[-1] for arm in node.children]
            joined = self._join_arms(values, kinds)
            made = self._unions(joined) - set().union(*map(self._unions, known))
            if node.metadata.get("declared_type") is not None:  # The place can ask for a union.
                made = set(filter(self._contains_type_parameter, made))
            if not made and not self._contains_unknown(joined):
                for value in values:
                    self._convert_storage(value, joined)
                self._record_type(node, joined)
                return
            self._raise_error(
                f"The arms of this match have different types: {', '.join(different)}",
                node,
                TypeMismatchError,
                code="E0373",
                note="Each arm knows more about the type parameters than the match does, so the arms are not joined",
                help="Give the match a type, as in `let value: T = match ...`, or return it",
            )
        for arm, kind in zip(node.children, kinds, strict=True) if known else ():
            if is_open(kind):  # An arm such as `[]` takes the type of the others.
                self._close_literal(arm.children[-1], known[0])
                self._check_arm_value(arm.children[-1], known[0])
        self._record_type(node, known[0] if known else kinds[0])


__all__ = ["EqualityAnalyzerMixin"]
