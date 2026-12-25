"""Name rules: unused-variable (L0001), unused-import (L0002), shadowed-variable (L0004), and unused-alias (L0006).

One walk over the parsed AST resolves names the way the analyzer scopes them: a block opens a scope, a binding is
visible from its declaration on, and a nested function sees the bindings of the functions around it. Any name the
walk cannot place is counted as a use, so a missed reference can only hide a finding, never invent one.
"""

from __future__ import annotations

from dataclasses import dataclass, fields, is_dataclass
from typing import Any

from src.linter.rules import SHADOWED_VARIABLE, UNUSED_ALIAS, UNUSED_IMPORT, UNUSED_VARIABLE, LintDiagnostic, Rule
from src.parser.schema import ASTNode, ASTType
from src.specialization.nodes import _walk_ast_nodes

FUNCTION_TYPES = {
    ASTType.FUNCTION_DECLARATION,
    ASTType.MAIN_DECLARATION,
    ASTType.LAMBDA_EXPRESSION,
    ASTType.CLASS_METHOD,
    ASTType.PROTOCOL_METHOD,
}
# Nodes whose string value names what they declare or a field, never a variable they read.
DECLARED_NAME_TYPES = {
    ASTType.CLASS_DECLARATION,
    ASTType.RECORD_DECLARATION,
    ASTType.REFINEMENT_DECLARATION,
    ASTType.TYPE_ALIAS_DECLARATION,
    ASTType.ENUM_DECLARATION,
    ASTType.EFFECT_DECLARATION,
    ASTType.TEST_DECLARATION,
    ASTType.MODULE_DECLARATION,
    ASTType.NAMED_ARGUMENT,
    ASTType.MAP_ENTRY,
    ASTType.CONTRACT_CLAUSE,
    ASTType.LITERAL_DECLARATION,
    ASTType.ROW_FIELD,
}
LITERAL_TYPES = {
    ASTType.STRING_LITERAL,
    ASTType.CHAR_LITERAL,
    ASTType.BYTE_LITERAL,
    ASTType.NUMBER_LITERAL,
    ASTType.INTEGER_LITERAL,
    ASTType.FLOAT_LITERAL,
    ASTType.COMPLEX_LITERAL,
    ASTType.BOOLEAN_LITERAL,
    ASTType.NONE_LITERAL,
    ASTType.ELLIPSIS_LITERAL,
    ASTType.NUMERIC_VALUE_PLACEHOLDER,
}
DECLARATION_TYPES = {ASTType.VARIABLE_DECLARATION, ASTType.CONSTANT_DECLARATION}


@dataclass(eq=False, slots=True)
class Binding:
    name: str
    node: ASTNode | None
    rule: Rule | None  # The rule that reports it unused; None for parameters and other names never reported.
    owner: ASTNode | None = None  # The import statement of a `from` import name.
    used: bool = False


# A scope maps each name to its bindings. Several imports can bind one root name (`import app.math`,
# `import app.text`); a use marks them all.
Scope = dict[str, list[Binding]]


class NameRules:
    """Collect the name findings of one parsed program."""

    def __init__(self, source_lines: list[str]) -> None:
        self.lines = source_lines
        self.scopes: list[Scope] = []
        self.findings: list[LintDiagnostic] = []

    def run(self, program: list[ASTNode]) -> list[LintDiagnostic]:
        self.scopes.append({})
        for statement in program:  # A type can stand before its declaration.
            exported = statement.type == ASTType.EXPORT_DECLARATION and statement.value == "declaration"
            alias = statement.children[0] if exported else statement
            if alias.type == ASTType.TYPE_ALIAS_DECLARATION:
                self.bind(alias.value, alias, None if exported else UNUSED_ALIAS)
        for statement in program:
            self.statement(statement)
        self.close(self.scopes.pop())
        return self.findings

    # Scopes and bindings.

    def block(self, statements: list[Any]) -> None:
        self.scopes.append({})
        for statement in statements:
            self.statement(statement)
        self.close(self.scopes.pop())

    def close(self, scope: Scope) -> None:
        for bindings in scope.values():
            for binding in bindings:
                if binding.rule is not None and not binding.used and not binding.name.startswith("_"):
                    self.report_unused(binding)

    def bind(self, name: str, node: ASTNode | None, rule: Rule | None, owner: ASTNode | None = None) -> None:
        if rule is UNUSED_VARIABLE and not name.startswith("_"):
            self.check_shadowing(name, node)
        self.scopes[-1].setdefault(name, []).append(Binding(name, node, rule, owner))

    def check_shadowing(self, name: str, node: ASTNode | None) -> None:
        # Module names are not checked: a local may reuse the name of a global, a function, or an import.
        for scope in reversed(self.scopes[1:-1]):
            if name in scope:
                outer = scope[name][-1].node
                line = outer.token.line if outer is not None and outer.token is not None else None
                self.report(
                    SHADOWED_VARIABLE,
                    f"`{name}` shadows a binding from an enclosing scope",
                    node,
                    name,
                    note=f"the shadowed binding is on line {line}" if line else None,
                )
                return

    def reference(self, name: str) -> None:
        for part in name.split("."):
            for scope in reversed(self.scopes):
                if part in scope:
                    for binding in scope[part]:
                        binding.used = True
                    break

    # The walk.

    def statement(self, node: Any, *, exported: bool = False) -> None:
        if not isinstance(node, ASTNode):
            self.walk(node)
        elif node.type in DECLARATION_TYPES:
            self.walk_fields(node.value)
            self.walk(node.children)
            self.bind(node.value.name, node, None if exported else UNUSED_VARIABLE)
        elif node.type == ASTType.DESTRUCTURING_DECLARATION and node.children:
            self.walk(node.children[:-1])
            self.walk(node.metadata)
            self.pattern(node.children[-1], None if exported else UNUSED_VARIABLE)
        elif node.type == ASTType.EXPORT_DECLARATION:
            # `export let x = ...` declares a public name; `export x, y` reads the names it exports.
            for child in node.children:
                self.statement(child, exported=True)
        elif node.type == ASTType.IMPORT_STATEMENT:
            self.import_statement(node)
        else:
            self.walk(node)

    def walk(self, value: Any) -> None:
        if isinstance(value, ASTNode):
            self.node(value)
        elif isinstance(value, str):
            self.reference(value)
        elif isinstance(value, (list, tuple)):
            for item in value:
                self.walk(item)
        elif isinstance(value, dict):
            for item in value.values():
                self.walk(item)
        elif is_dataclass(value) and not isinstance(value, type):
            self.walk_fields(value)

    def walk_fields(self, value: Any) -> None:
        for field in fields(value):
            if field.name != "name":
                self.walk(getattr(value, field.name))

    def node(self, node: ASTNode) -> None:
        kind = node.type
        if kind in FUNCTION_TYPES:
            self.function(node)
        elif kind == ASTType.FOR_STATEMENT and isinstance(node.value, list):
            targets = node.value
            self.walk(node.children[len(targets)])
            self.scopes.append({})
            for target in targets:
                # A pattern has a hidden name, and its own names are declared in the body.
                if isinstance(target, ASTNode) and isinstance(target.value, str) and target.value[0] not in "_.":
                    self.bind(target.value, target, UNUSED_VARIABLE)
            self.walk(node.metadata)
            for statement in node.children[len(targets) + 1 :]:
                self.statement(statement)
            self.close(self.scopes.pop())
        elif kind == ASTType.MATCH_ARM and node.children:
            self.scopes.append({})
            self.pattern(node.children[0])
            for child in node.children[1:]:
                self.statement(child)
            self.close(self.scopes.pop())
        elif kind == ASTType.CATCH_CLAUSE:
            self.scopes.append({})
            if node.value is not None:
                self.pattern(node.value)
            for statement in node.children:
                self.statement(statement)
            self.close(self.scopes.pop())
        elif kind == ASTType.HANDLER_CLAUSE and isinstance(node.value, tuple) and len(node.value) == 3:
            effect, _, parameters = node.value
            self.walk(effect)
            self.scopes.append({})
            for name in parameters:
                self.bind(str(name), None, None)
            for statement in node.children:
                self.statement(statement)
            self.close(self.scopes.pop())
        elif kind == ASTType.PERFORM_EXPRESSION and isinstance(node.value, tuple):
            self.walk(node.value[0])  # The effect; its operation is no variable.
            self.walk(node.metadata)
            self.block(node.children)
        elif kind == ASTType.CLASS_MEMBER_ACCESS:
            self.walk(node.value)  # The receiver.
            self.walk(node.metadata)
            self.members(node.children)
        elif kind == ASTType.SAFE_MEMBER_EXPRESSION and len(node.children) == 2:
            self.walk(node.children[0])
            self.members(node.children[1:])
        elif kind == ASTType.ASSIGNMENT_EXPRESSION and self.plain_write(node):
            # Writing a variable is not a use of it.
            self.walk(node.children[1:])
        elif kind == ASTType.RECORD_DECLARATION:
            self.walk({key: value for key, value in node.metadata.items() if key != "contract"})
            self.block(node.children)
            self.contract(node, [child.value.name for child in node.children if child.type == ASTType.RECORD_FIELD])
        elif kind == ASTType.REFINEMENT_DECLARATION:
            self.walk(node.metadata["base"])
            self.scopes.append({"value": [Binding("value", None, None)]})
            self.walk(node.metadata["where"])
            self.scopes.pop()
        else:
            if kind not in DECLARED_NAME_TYPES and kind not in LITERAL_TYPES:
                self.walk(node.value)
            self.walk(node.metadata)
            self.block(node.children)

    def members(self, nodes: list[Any]) -> None:
        """Walk a member chain: a member's name is not a variable, but a method call's arguments are read."""
        for member in nodes:
            if isinstance(member, ASTNode) and member.type == ASTType.CLASS_MEMBER_ACCESS:
                self.walk(member.metadata)
                self.members(member.children)
            elif isinstance(member, ASTNode) and member.type == ASTType.CALL_EXPRESSION:
                self.walk(member.metadata)
                self.block(member.children)
            else:
                self.walk(member)

    @staticmethod
    def plain_write(node: ASTNode) -> bool:
        token = node.token
        return (
            token is not None
            and token.value in {"=", ":="}
            and len(node.children) == 2
            and isinstance(node.children[0], ASTNode)
            and node.children[0].type == ASTType.IDENTIFIER
        )

    def function(self, node: ASTNode) -> None:
        declaration = getattr(node.value, "fn", node.value)
        if not is_dataclass(declaration):
            self.walk(node.value)
            self.block(node.children)
            return
        self.walk_fields(declaration)
        self.walk({key: value for key, value in node.metadata.items() if key != "contract"})
        self.scopes.append({})
        for parameter in getattr(declaration, "params", []):
            self.bind(parameter.name, None, None)
        self.contract(node, ["result"])
        self.block(node.children)
        self.close(self.scopes.pop())

    def contract(self, node: ASTNode, names: list[str]) -> None:
        """Read the clauses of a function or a record, where some names have a meaning of their own."""
        self.scopes.append({name: [Binding(name, None, None)] for name in names})
        for clause in node.metadata.get("contract", ()):
            self.walk(clause.children)
        self.scopes.pop()

    def pattern(self, node: Any, rule: Rule | None = UNUSED_VARIABLE) -> None:
        """Bind the names a pattern declares in the current scope and read the names it refers to."""
        if not isinstance(node, ASTNode):
            self.walk(node)
            return
        kind = node.type
        if kind in {ASTType.IDENTIFIER_PATTERN, ASTType.IDENTIFIER}:
            if isinstance(node.value, str) and node.value != "_":
                self.bind(node.value, node, rule)
            return
        if kind in {ASTType.BINDING_PATTERN, ASTType.REST_PATTERN}:
            self.walk(node.metadata)
            for child in node.children:
                self.pattern(child, rule)
            if isinstance(node.value, str) and node.value != "_":
                self.bind(node.value, node, rule)
            return
        if kind == ASTType.OR_PATTERN and node.children:
            # Every alternative binds the same names; the first one stands for them all.
            self.pattern(node.children[0], rule)
            for alternative in node.children[1:]:
                self.walk_pattern_reads(alternative)
            return
        self.pattern_value(node)
        self.walk(node.metadata)
        for child in node.children:
            self.pattern(child, rule)

    def pattern_value(self, node: ASTNode) -> None:
        if node.type == ASTType.STRUCT_PATTERN and isinstance(node.value, str):
            self.type_reference(node.value)
        elif node.type not in DECLARED_NAME_TYPES and node.type not in LITERAL_TYPES:
            self.walk(node.value)

    def type_reference(self, name: str) -> None:
        """Read the name of a struct pattern: a record, a class or a variant, and never a variable."""
        self.reference(name)

    def walk_pattern_reads(self, node: Any) -> None:
        if isinstance(node, ASTNode) and node.type not in {
            ASTType.IDENTIFIER_PATTERN,
            ASTType.BINDING_PATTERN,
            ASTType.REST_PATTERN,
        }:
            self.pattern_value(node)
            self.walk(node.metadata)
        if isinstance(node, ASTNode):
            for child in node.children:
                self.walk_pattern_reads(child)

    def import_statement(self, node: ASTNode) -> None:
        if node.children:
            for imported in node.children:
                if isinstance(imported, ASTNode) and isinstance(imported.value, tuple):
                    self.bind(imported.value[1], imported, UNUSED_IMPORT, node)
            return
        alias = node.metadata.get("alias")
        self.bind(alias or str(node.value).split(".")[0], node, UNUSED_IMPORT)

    # Findings.

    def report_unused(self, binding: Binding) -> None:
        node = binding.node
        if binding.rule is UNUSED_IMPORT and node is not None and node.type == ASTType.IMPORT_STATEMENT:
            self.report(UNUSED_IMPORT, f"unused import `{node.value}`", node, str(node.value))
        elif binding.rule is UNUSED_IMPORT and node is not None:
            finding = self.report(UNUSED_IMPORT, f"unused import `{binding.name}`", node, node.value[0])
            finding.fix = (binding.owner, node)
        elif binding.rule is UNUSED_ALIAS:
            self.report(UNUSED_ALIAS, f"unused type alias `{binding.name}`", node, binding.name)
        else:
            self.report(UNUSED_VARIABLE, f"unused variable `{binding.name}`", node, binding.name)

    def report(self, rule: Rule, message: str, node: ASTNode | None, name: str, note: str | None = None):
        line, column, end = self.name_span(node, name)
        finding = LintDiagnostic(message, rule, line, column, end, note=note)
        self.findings.append(finding)
        return finding

    def name_span(self, node: ASTNode | None, name: str) -> tuple[int | None, int | None, int | None]:
        token = node.token if node is not None else None
        if token is None or not token.line:
            return None, None, None
        line, column = token.line, token.column or 1
        text = self.lines[line - 1] if 0 < line <= len(self.lines) else ""
        start = text.find(name, column - 1)
        if start < 0:
            return line, column, None
        return line, start + 1, start + 1 + len(name)


def mark_variants(program: dict[str, Any], analyzed: dict[str, Any]) -> None:
    """Mark the patterns that the analyzer found to be variants: as written, `Empty` may also be a new name."""
    variants = {
        (node.token.line, node.token.column)
        for node in _walk_ast_nodes(analyzed)
        if "enum_variant" in node.metadata and node.token is not None
    }
    for node in _walk_ast_nodes(program) if variants else ():
        if node.type == ASTType.IDENTIFIER_PATTERN and (node.token.line, node.token.column) in variants:
            node.type = ASTType.STRUCT_PATTERN


def name_findings(program: list[ASTNode], source_lines: list[str]) -> list[LintDiagnostic]:
    return NameRules(source_lines).run(program)
