"""Static fields: one variable of the module for each, which the class names.

`static count: int32 = 0` in `class A` becomes the module variable `A.count`, declared where the class is. It then
has the storage, the initialization order and the ownership of any other module variable.
"""

from typing import Any

from src.analyzer.base import AnalyzerBase
from src.analyzer.schema import SemanticError
from src.analyzer.symbols import ClassSymbol, ModuleSymbol, VariableSymbol, linkable_codegen_name
from src.analyzer.types import OptionType
from src.analyzer.walk import executed_nodes
from src.parser.schema import ASTDeclaration, ASTNode, ASTType

LITERALS = {
    ASTType.ARRAY_LITERAL,
    ASTType.BOOLEAN_LITERAL,
    ASTType.BYTE_LITERAL,
    ASTType.CHAR_LITERAL,
    ASTType.COMPLEX_LITERAL,
    ASTType.COMPTIME_EXPRESSION,
    ASTType.FLOAT_LITERAL,
    ASTType.INTEGER_LITERAL,
    ASTType.LIST_LITERAL,
    ASTType.MAP_ENTRY,
    ASTType.MAP_LITERAL,
    ASTType.MATRIX_LITERAL,
    ASTType.NONE_LITERAL,
    ASTType.SET_LITERAL,
    ASTType.STRING_LITERAL,
    ASTType.TUPLE_LITERAL,
    ASTType.UNARY_EXPRESSION,
}
# Declarations whose body does not run where it is written.
DEFINITIONS = {
    ASTType.CLASS_DECLARATION,
    ASTType.EFFECT_DECLARATION,
    ASTType.EXTERN_DECLARATION,
    ASTType.FUNCTION_DECLARATION,
    ASTType.IMPORT_STATEMENT,
    ASTType.LITERAL_DECLARATION,
    ASTType.MAIN_DECLARATION,
    ASTType.PROTOCOL_DECLARATION,
    ASTType.RECORD_DECLARATION,
    ASTType.REFINEMENT_DECLARATION,
    ASTType.TYPE_ALIAS_DECLARATION,
    ASTType.ENUM_DECLARATION,
    ASTType.TEST_DECLARATION,
}


def hoist_static_fields(body: list[ASTNode]) -> None:
    """Move the static fields of each class into module variables, in place.

    A literal needs nothing from the module, so its field is ready before the first statement. Any other field is
    initialized where its class is declared, and so is an array, whose length can be a constant of the module.
    """
    ready: list[ASTNode] = []
    placed: list[ASTNode] = []
    for node in body:
        placed.append(node)
        while node.type == ASTType.DECORATOR and node.children:
            node = node.children[0]
        if node.type != ASTType.CLASS_DECLARATION:
            continue
        static = [item for item in node.children if item.type == ASTType.CLASS_ATTRIBUTE and item.value.is_static]
        if not static:
            continue
        node.children = [item for item in node.children if item not in static]
        node.metadata["static_fields"] = static
        for field in static:
            declared = field.value
            variable = ASTNode(
                ASTType.CONSTANT_DECLARATION if declared.is_const else ASTType.VARIABLE_DECLARATION,
                ASTDeclaration(
                    f"{node.value}.{declared.name}", declared.attr_type, declared.type_name, declared.declared_type
                ),
                field.children,
                field.token,
                {"static_field": True},
            )
            field.children = []
            value = variable.children[0]
            literal = all(item.type in LITERALS for item in executed_nodes([value])) and not any(
                item.type == ASTType.GENERIC_TYPE and str(item.value).lower() == "array"
                for item in executed_nodes([declared.declared_type])
            )
            (ready if literal else placed).append(variable)
    body[:] = ready + placed


class StaticFieldAnalyzerMixin(AnalyzerBase):
    def _declare_static_fields(self, node: ASTNode, class_symbol: ClassSymbol) -> None:
        """Register the static fields of a class, so that code above the class can use them."""
        for field in node.metadata.get("static_fields", ()):
            declared = field.value
            if declared.name in class_symbol.static_fields:
                continue
            if class_symbol.type_parameters:
                self._raise_error(
                    f"Generic class '{class_symbol.name}' cannot declare the static field '{declared.name}'",
                    field,
                    code="E0381",
                    help="Declare it in a class without type parameters, or as a variable of the module",
                )
            kind = self._attribute_type(field)  # type: ignore[attr-defined]
            class_symbol.static_fields[declared.name] = VariableSymbol(
                f"{class_symbol.name}.{declared.name}",
                kind,
                codegen_name=linkable_codegen_name(
                    self._module_namespace,  # type: ignore[attr-defined]
                    f"{class_symbol.name}.{declared.name}",
                ),
                is_mutable=not declared.is_const,
                is_const=declared.is_const,
                is_initialized=True,
                is_pub=declared.is_pub,
            )

    def _visit_declaration(self, node: ASTNode, *, is_mutable: bool) -> None:
        if node.metadata.get("static_field"):
            value = node.children[0]
            missing = value.type == ASTType.NONE_LITERAL and value.token is None
            if missing and not isinstance(self._declared_type(node.value, node), OptionType):
                self._raise_error(f"Static field '{node.value.name}' requires an initializer", node, code="E0367")
        super()._visit_declaration(node, is_mutable=is_mutable)  # type: ignore[misc]

    def _check_static_names(self, node: ASTNode, class_symbol: ClassSymbol) -> None:
        """A static field shares the names of the class with its other members and with those of its bases."""
        static = {field.value.name: field for field in node.metadata.get("static_fields", ())}
        bases = [class_symbol.owner(name) for name in class_symbol.mro[1:]]
        for member in (*node.children, *static.values()):
            if member.type not in {ASTType.CLASS_ATTRIBUTE, ASTType.CLASS_METHOD}:
                continue
            name = member.value.fn.name if member.type == ASTType.CLASS_METHOD else member.value.name
            if name in static and static[name] is not member:
                self._raise_error(f"Member '{name}' already declared", member, code="E0360")
            for base in bases:
                if isinstance(base, ClassSymbol) and (
                    name in base.static_fields or name in static and (name in base.attributes or name in base.methods)
                ):
                    self._raise_error(f"Member '{name}' hides a member of '{base.name}'", member, code="E0377")

    def _static_field(self, class_symbol: ClassSymbol, name: str) -> tuple[ClassSymbol, VariableSymbol] | None:
        for owner_name in class_symbol.mro or (class_symbol.name,):
            owner = class_symbol.owner(owner_name)
            if isinstance(owner, ClassSymbol) and name in owner.static_fields:
                return owner, owner.static_fields[name]
        return None

    def _static_field_namespace(self, class_symbol: ClassSymbol, member: ASTNode) -> ModuleSymbol | None:
        """Present the class as the module of its static field, when the member names one."""
        found = self._static_field(class_symbol, str(member.value))
        if found is None or member.type != ASTType.CLASS_MEMBER_ACCESS:
            return None
        owner, field = found
        self._validate_class_member_visibility(owner, str(member.value), field, member, "attribute")  # type: ignore[attr-defined]
        return ModuleSymbol(class_symbol.name, class_symbol.type, members={str(member.value): field})

    def _check_static_field_order(self) -> None:
        """Reject a field that a statement can use before the field's initializer runs."""
        body = self._ast.get("body", [])
        definitions: dict[int, ASTNode] = {}
        waiting: dict[str, ASTNode] = {}
        for node in body:
            declared = self._decorated_declaration(node)  # type: ignore[attr-defined]
            name = str(getattr(declared.value, "name", declared.value))
            if (symbol := self.current_scope.lookup(name)) is not None:
                definitions[id(symbol)] = node
            if node.metadata.get("static_field"):
                waiting[linkable_codegen_name(self._module_namespace, name)] = node  # type: ignore[attr-defined]
        for node in body:
            if not waiting:
                return
            if node.type in DEFINITIONS:
                continue
            pending: list[Any] = [node]
            if node.type == ASTType.DECORATOR:
                # Applying a decorator does not run the declaration below it.
                pending = []
                while node.type == ASTType.DECORATOR:
                    pending.append(node.value)
                    node = node.children[0]
            reached: set[int] = set()
            while pending:
                for item in executed_nodes([pending.pop()]):
                    for used in self._used_symbols(item):
                        if isinstance(used, VariableSymbol) and str(used.codegen_name) in waiting:
                            self.diagnostics.append(self._early_use(waiting.pop(str(used.codegen_name)), node))
                        if id(used) in definitions and id(used) not in reached:
                            reached.add(id(used))
                            pending.append(definitions[id(used)])
            if node.metadata.get("static_field"):
                waiting.pop(linkable_codegen_name(self._module_namespace, node.value.name), None)  # type: ignore[attr-defined]

    def _used_symbols(self, node: ASTNode) -> list[object]:
        """Return what a name in this node resolved to, and the bases of a class, whose methods it has."""
        found: list[object] = [
            node.metadata.get(key) for key in ("resolved_symbol", "resolved_receiver_symbol", "module_value_symbol")
        ]
        if (
            node.type == ASTType.CLASS_MEMBER_ACCESS
            and node.children
            and node.metadata.keys().isdisjoint({"receiver_type", "resolved_local_receiver"})
        ):
            # A class before the dot; a member of the chain has the type of its receiver.
            found.append(self.current_scope.lookup(str(node.value)))
        for symbol in list(found):
            if isinstance(symbol, ClassSymbol):
                found.extend(symbol.owner(name) for name in symbol.mro[1:])
        return found

    def _early_use(self, field: ASTNode, statement: ASTNode) -> SemanticError:
        try:
            line = statement.token.line if statement.token else None
            self._raise_error(
                f"Static field '{field.value.name}' can be used before it is initialized",
                field,
                code="E0367",
                note=f"The statement on line {line} runs first and can reach it",
                help="Declare the class above that statement",
            )
        except SemanticError as error:
            return error


__all__ = ["StaticFieldAnalyzerMixin", "hoist_static_fields"]
