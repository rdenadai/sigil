"""Declare refinement types, and check every value that enters one.

A declaration becomes functions, as a contract does, so generics, imports and purity need no rule of their own:

    type Port = int32 where value > 0       pure fn Port$contract$where1(value: int32) -> bool:
                                                return value > 0
                                            fn Port$contract$check(value: int32) -> Port:
                                                assert Port$contract$where1(value)
                                                return value
                                            fn Port$contract$from(value: int32) -> Result[Port, RefinementError]:
                                                return Port$contract$where1(value) ? Ok(value) : Err(...)

`Port(x)` calls the second, and `Port.from(x)` the third. A place whose type has a refinement takes only a value of that
refinement, or a literal, which is checked here when the constant folder can do it.
"""

from __future__ import annotations

from typing import Any

from src.analyzer.comptime import UNKNOWN_INTEGER
from src.analyzer.contracts.folding import LENGTHS, constant
from src.analyzer.contracts.lowering import call_node, identifier_node
from src.analyzer.contracts.names import REFINEMENT_ERROR, check_name, clause_name, convert_name
from src.analyzer.conversions import arms_of
from src.analyzer.refinements.domain import domain_of
from src.analyzer.refinements.types import UncheckedLiteral, changing_part, refined_type
from src.analyzer.refinements.comptime_parts import ComptimePartsMixin
from src.analyzer.schema import TypeMismatchError
from src.analyzer.static_values import STATIC_METHODS
from src.analyzer.statements import INTEGER_LIMITS
from src.analyzer.symbols import AliasSymbol, FunctionSymbol, RefinementSymbol, qualified_codegen_name
from src.analyzer.type_parts import holds_refinement
from src.analyzer.types import (
    FLOAT32,
    FLOAT64,
    ClassType,
    JunctionType,
    OptionType,
    SemanticType,
    UnionType,
    UnknownType,
    can_assign,
)
from src.comptime.values import VALUE_TYPE
from src.lexer import TokenAnnotationTypes, TokenOperator
from src.parser.schema import ASTFunctionDeclaration, ASTNode, ASTType, ASTTypeValue

_LITERALS = {
    ASTType.INTEGER_LITERAL,
    ASTType.FLOAT_LITERAL,
    ASTType.BOOLEAN_LITERAL,
    ASTType.BYTE_LITERAL,
    ASTType.CHAR_LITERAL,
    ASTType.STRING_LITERAL,
    ASTType.COMPTIME_EXPRESSION,
}


def signed_literal(node: ASTNode) -> bool:
    """Tell whether a value is one scalar literal, with or without a minus."""
    negative = node.type == ASTType.UNARY_EXPRESSION and node.value == TokenOperator.MINUS
    return (node.children[0] if negative else node).type in _LITERALS


class RefinementAnalyzerMixin(ComptimePartsMixin):
    def _declare_refinements(self: Any) -> None:
        """Declare the refinement types of the module and make their functions; a base can be declared after its use."""
        declarations = map(self._decorated_declaration, self._ast.get("body", []))
        nodes: dict[str, ASTNode] = {}
        for node in declarations:
            if node.type == ASTType.REFINEMENT_DECLARATION:
                if node.value in nodes or self.current_scope.contains_local(node.value):
                    self._raise_error(f"Type '{node.value}' already declared", node, code="E0360")
                nodes[node.value] = node
        if not nodes:
            return
        open_names: list[str] = []

        def declare(name: str) -> None:
            node = nodes[name]
            if name in open_names:
                self._raise_error(f"The type '{name}' has no end: it is its own base", node, code="E0400")
            open_names.append(name)
            base = str(self._written_base(node.metadata["base"]).value)
            if base in nodes and not self.current_scope.contains_local(base):
                declare(base)
                self._bind_aliases()
            open_names.pop()
            if not self.current_scope.contains_local(name):
                self._declare_refinement(name, node)

        for name in nodes:
            declare(name)

    def _written_base(self: Any, written: ASTNode) -> ASTNode:
        """Return what a chain of aliases names."""
        passed: list[object] = []
        while isinstance(symbol := self.current_scope.lookup(str(written.value)), AliasSymbol):
            if symbol.is_known or any(symbol is item for item in passed):
                break
            passed.append(symbol)
            written = symbol.declaration.metadata["base"]
        return written

    def _declare_refinement(self: Any, name: str, node: ASTNode) -> None:
        clause = node.metadata["where"]
        written = node.metadata["base"]
        base = self._type_from_ast(written)
        if isinstance(base, UnknownType) and any(
            item.type == ASTType.CLASS_DECLARATION and item.value == written.value
            for item in map(self._decorated_declaration, self._ast["body"])
        ):
            base = ClassType(written.value)
        if isinstance(base, UnknownType):
            self._raise_error(f"Unknown type '{written.value}'", written, code="E0361")
        codegen_name = qualified_codegen_name(self._module_namespace, name)
        kind: Any = refined_type(codegen_name, base)
        if kind is None:
            part = changing_part(base)
            self._raise_error(
                f"A refinement cannot have the base '{base}'",
                written,
                TypeMismatchError,
                code="E0400",
                note=f"The part '{part}' cannot be in it" if part != base else None,
                help="Use a number, a bool, a char, a string, a tuple, a record, or another refinement: "
                "the check has to stay true, so the value cannot change",
            )
        base_symbol = getattr(base, "symbol", None)
        entry = self._entry(clause, clause_name(name, "where", 1), {"value": written.value})
        entry.metadata["owner"] = name
        entry.metadata["module"] = self._module_namespace
        entry.metadata["text"] = clause.metadata["source_text"]
        entry.metadata["source_text"] = f"{name} requires {clause.metadata['source_text']}"
        symbol = RefinementSymbol(
            name,
            kind,
            codegen_name=codegen_name,
            clauses=(*(base_symbol.clauses if base_symbol else ()), entry),
            declaration=node,
        )
        object.__setattr__(kind, "symbol", symbol)
        self.current_scope.define(name, symbol)
        self._ast["body"].extend(self._refinement_functions(symbol, base_symbol, base, clause))

    def _refinement_functions(
        self: Any, symbol: RefinementSymbol, base_symbol: RefinementSymbol | None, base: SemanticType, clause: ASTNode
    ) -> list[ASTNode]:
        token = clause.token
        name = symbol.name

        def place(kind: SemanticType) -> ASTTypeValue:
            return ASTTypeValue(
                "value", TokenAnnotationTypes.OBJECT, declared_type=identifier_node(kind, token), has_annotation=True
            )

        def value() -> ASTNode:
            node = identifier_node("value", token)
            node.metadata["refined"] = True  # What came before it checked the value.
            return node

        def holds(entry: ASTNode, index: int) -> ASTNode:
            node = call_node(entry.metadata["check"], [value()], (), token)
            if base_symbol is not None and index < len(base_symbol.checks):
                node.metadata["resolved_symbol"] = base_symbol.checks[index]
            return node

        def function(
            named: str, taken: SemanticType, returns: ASTNode, body: list[ASTNode], **metadata: Any
        ) -> ASTNode:
            declaration = ASTFunctionDeclaration(
                named, [place(taken)], TokenAnnotationTypes.OBJECT, None, returns, is_pure=named.endswith("where1")
            )
            return ASTNode(ASTType.FUNCTION_DECLARATION, declaration, body, token, metadata)

        kind = identifier_node(symbol.type, token)
        wide = symbol.type.wide
        assert wide is not None
        tests = [
            ASTNode(ASTType.ASSERT_STATEMENT, "assert", [holds(entry, index)], entry.token, {"contract": entry})
            for index, entry in enumerate(symbol.clauses)
        ]
        tests[0].metadata["takes_call"] = True
        result = call_node("Ok", [value()], (), token)
        for index, entry in reversed(list(enumerate(symbol.clauses))):
            fields = {"type_name": name, "message": f"requires {entry.metadata['text']}"}
            error = ASTNode(
                ASTType.RECORD_LITERAL,
                REFINEMENT_ERROR,
                [
                    ASTNode(
                        ASTType.NAMED_ARGUMENT, field_name, [ASTNode(ASTType.STRING_LITERAL, text, [], token)], token
                    )
                    for field_name, text in fields.items()
                ],
                token,
            )
            failed = call_node("Err", [error], (), token)
            result = ASTNode(ASTType.TERNARY_EXPRESSION, None, [holds(entry, index), result, failed], token)
        condition = ASTNode(
            ASTType.RETURN_STATEMENT, "return", [clause.children[0]], token, {"contract_clause": clause.value}
        )
        outcome = ASTNode(ASTType.GENERIC_TYPE, "Result", [kind, identifier_node(REFINEMENT_ERROR, token)], token)
        boolean = identifier_node(TokenAnnotationTypes.BOOL, token)
        return [
            function(clause_name(name, "where", 1), base, boolean, [condition]),
            function(
                check_name(name),
                wide,
                kind,
                [*tests, ASTNode(ASTType.RETURN_STATEMENT, "return", [value()], token)],
                requires=symbol.clauses,
            ),
            function(convert_name(name), wide, outcome, [ASTNode(ASTType.RETURN_STATEMENT, "return", [result], token)]),
        ]

    def _bind_refinements(self: Any) -> None:
        """Keep the functions of each refinement with it, where a module that imports the type finds them."""
        self._read_module_constants()
        for symbol in list(self.current_scope.symbols.values()):
            if isinstance(symbol, RefinementSymbol) and symbol.check is None:
                base = getattr(symbol.type.parent, "symbol", None)
                own = self.current_scope.lookup(clause_name(symbol.name, "where", 1))
                symbol.checks = (*(base.checks if base is not None else ()), own)
                symbol.check = self.current_scope.lookup(check_name(symbol.name))
                symbol.convert = self.current_scope.lookup(convert_name(symbol.name))
                symbol.domain = domain_of(
                    (clause.metadata["condition"] for clause in symbol.clauses),
                    is_float=symbol.type.wide in {FLOAT32, FLOAT64},
                    knows_len=bool(self._known_lengths()),
                )

    def _visit_RefinementDeclaration(self: Any, node: ASTNode) -> None:
        symbol = self.current_scope.lookup(node.value)
        if not isinstance(symbol, RefinementSymbol) or symbol.declaration is not node:
            self._raise_error(f"The type '{node.value}' has to be declared outside of functions", node, code="E0400")

    # The two conversions.

    def _visit_refinement_call(self: Any, node: ASTNode, call: ASTNode, symbol: RefinementSymbol) -> ASTNode:
        """Turn `Port(x)` or `Port.from(x)`, which `call` holds, into a call of the function that checks."""
        function = symbol.check if call.value != "from" else symbol.convert
        shown = f"{symbol.name}.from" if call.value == "from" else symbol.name
        if len(call.children) != 1 or call.children[0].type in {ASTType.NAMED_ARGUMENT, ASTType.SPREAD_EXPRESSION}:
            self._raise_error(f"'{shown}' takes one value to check", call, code="E0306")
        assert function is not None
        node.type, node.value, node.children = ASTType.CALL_EXPRESSION, function.name, call.children
        node.metadata = {"resolved_symbol": function}
        return self._visit_CallExpression(node)

    def _visit_refinement_member(self: Any, node: ASTNode, member: ASTNode, symbol: RefinementSymbol) -> ASTNode:
        if member.value in STATIC_METHODS:
            return self._visit_static_value(node, member, symbol.type)
        if member.type != ASTType.CALL_EXPRESSION and member.value == "from":
            assert symbol.convert is not None
            self._read_method(member, symbol.convert.type, on_type=True)
        if member.type != ASTType.CALL_EXPRESSION or member.value != "from":
            self._raise_error(
                f"The type '{symbol.name}' has no member '{member.value}'",
                member,
                code="E0362",
                help=f"`{symbol.name}.from(x)` returns a Result, and `{symbol.name}(x)` stops the program when x is "
                "not valid",
            )
        return self._visit_refinement_call(node, member, symbol)

    # Values that enter a refinement without a conversion.

    def _placed_type(self: Any, node: ASTNode, expected: SemanticType) -> SemanticType:
        """Return the type of a value for a place of type ``expected``.

        An operation sees the base type of a value, so only this and `_value_type` tell that it has a refinement.
        """
        if not holds_refinement(expected):
            return self._node_type(node)
        self._fit_refinement(node, expected)
        return self._value_type(node)

    def _fit_refinement(self: Any, node: ASTNode, expected: SemanticType) -> None:
        """Check the literals in a value whose place has a refinement; report another value that is not checked."""
        actual = self._value_type(node)
        if can_assign(expected, actual):
            return
        target = expected
        while isinstance(target, OptionType):
            target = target.inner
        arms = arms_of(node)
        if arms:
            self._leave_union(node)
            for arm in arms:
                self._fit_refinement(arm, expected)
            if isinstance(target, UnionType):
                self._join_refined_arms(node, arms, expected)
            elif all(can_assign(expected, self._value_type(arm)) for arm in arms):
                self._record_type(node, expected)
            return
        if node.type == ASTType.COMPTIME_EXPRESSION and self._enter_comptime_parts(node, expected):
            return
        if isinstance(actual, JunctionType) and (
            isinstance(target, JunctionType) or getattr(self, "_junction_call_binding", False)
        ):
            self._fit_junction(node, target, actual)
            return
        if isinstance(target, UnionType):
            target = self._refined_member(target, actual) or self._literal_member(node, target)
        if target is None or not holds_refinement(target):
            return
        if node.type == ASTType.COALESCE_EXPRESSION:
            held = self._value_type(node.children[0])
            if isinstance(held, OptionType) and can_assign(expected, held.inner):
                self._fit_refinement(node.children[1], expected)
                if can_assign(expected, self._value_type(node.children[1])):
                    self._record_type(node, expected)
            return
        if target.wide is not None:
            self._enter_refinement(node, target, actual)
            return
        slots = self._literal_slots(node, target)
        if slots is not None:
            for child, kind, _ in slots:
                if child.type != ASTType.SPREAD_EXPRESSION:
                    self._fit_refinement(child, kind)
            if all(
                can_assign(target if child.type == ASTType.SPREAD_EXPRESSION else kind, self._value_type(child))
                for child, kind, _ in slots
            ):
                self._record_type(node, target)

    def _join_refined_arms(self: Any, node: ASTNode, arms: list[ASTNode], expected: SemanticType) -> None:
        """Give a choice between members of a union the type of the place, which the join of the arms widened."""
        kinds = {self._value_type(arm) for arm in arms}
        if len(kinds) == 1:
            self._record_type(node, *kinds)
        elif all(can_assign(expected, kind) for kind in kinds):
            for arm in arms:
                self._enter_union(arm, expected)
            self._record_type(node, expected)

    @staticmethod
    def _refined_member(target: UnionType, actual: SemanticType) -> SemanticType | None:
        wide = actual.wide or actual
        return next((kind for kind in target.members if kind.wide is not None and can_assign(kind.wide, wide)), None)

    def _enter_refinement(self: Any, node: ASTNode, target: SemanticType, actual: SemanticType) -> None:
        wide: Any = target.wide
        if "refined" in node.metadata:
            self._record_type(node, target)
            return
        symbol: Any = getattr(target, "symbol", None)
        number = self._constant_integer(node)
        fixed = number is not None and self._is_fixed_integer(node)
        written = node.children[0] if node.type == ASTType.UNARY_EXPRESSION else node
        # Only a build knows the value of some `comptime` expressions, and a check accepts them.
        unknown = (
            number is UNKNOWN_INTEGER
            or written.type == ASTType.COMPTIME_EXPRESSION
            and VALUE_TYPE not in written.metadata
        )
        if not fixed and not signed_literal(node):
            self._reject_unchecked(node, target, actual, symbol.name)
        self._contextualize_literal(node, wide)
        if wide in INTEGER_LIMITS and fixed:
            self._validate_literal_range(wide, node, node)
            if self._node_type(node) != wide:
                self._fold_integer(node, wide)
        self._convert_storage(node, wide, element=True)
        if not can_assign(wide, self._node_type(node)):
            self._reject_unchecked(node, target, actual, symbol.name)
        converted = self._node_type(node) != wide
        if converted:
            self._wrap_conversion(node, self._node_type(node))
            self._record_type(node, wide)
        if unknown:
            self._record_type(node, target)
            return
        given = number if fixed else constant(node.children[0] if converted else node, {})
        values = {**self._known_lengths(), **({} if given is None else {"value": given})}
        answers = [constant(clause.metadata["condition"], values) for clause in symbol.clauses]
        if False in answers:
            self._reject_refined_value(node, symbol.clauses[answers.index(False)], given, symbol.name)
        if None not in answers:
            self._record_type(node, target)
            return
        # Only a run can tell.
        literal = ASTNode(node.type, node.value, node.children, node.token, node.metadata)
        self._record_type(literal, wide)
        self._visit_refinement_call(node, call_node(symbol.name, [literal], (), node.token), symbol)
        self.unchecked_literals.append(UncheckedLiteral(node, literal, symbol, given))

    def _reject_refined_value(self: Any, node: ASTNode, clause: ASTNode, value: object, name: str) -> None:
        text = "This value" if value is None else str(value).lower() if isinstance(value, bool) else repr(value)
        owner = clause.metadata["owner"]
        self._raise_error(
            f"{text} is not a valid {name}: requires {clause.metadata['text']}",
            node,
            code="E0401",
            note=f"The condition is part of '{owner}'" if owner != name else None,
        )

    def _known_lengths(self: Any) -> dict[str, bool]:
        """Let the constant folder use `len` when the module gives that name no other meaning."""
        found = self.current_scope.lookup("len")
        return {LENGTHS: True} if isinstance(found, FunctionSymbol) and found.is_builtin else {}

    def _reject_unchecked(self: Any, node: ASTNode, target: SemanticType, actual: SemanticType, name: str) -> None:
        assert target.wide is not None
        if not can_assign(target.wide, actual):
            self._raise_error(f"Cannot assign {actual} to {target}", node, TypeMismatchError, code="E0300")
        self._raise_error(
            f"Cannot use {actual} as {target} without a check",
            node,
            TypeMismatchError,
            code="E0300",
            help=f"`{name}(...)` stops the program when the value is not valid, and `{name}.from(...)` returns a Result",
        )


__all__ = ["RefinementAnalyzerMixin", "signed_literal"]
