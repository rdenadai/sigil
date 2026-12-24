"""Declaration of enums and construction of their variants."""

from __future__ import annotations

from src.analyzer.base import AnalyzerBase
from src.analyzer.open_literals import without_call_parameters
from src.analyzer.open_types import OpenType, is_open
from src.analyzer.schema import TypeMismatchError
from src.analyzer.symbols import EnumSymbol, RecordSymbol, qualified_codegen_name
from src.analyzer.types import UNKNOWN, EnumType, OptionType, SemanticType, TypeParameterType, UnionType, UnknownType
from src.analyzer.type_parts import component_types, too_deep_to_specialize
from src.parser.schema import ASTNode, ASTType


def hoist_variants(body: list[ASTNode]) -> None:
    """Move the variants of each enum before it, in place, so that every stage declares them as records."""
    placed: list[ASTNode] = []
    for node in body:
        if node.type == ASTType.ENUM_DECLARATION and node.children:
            node.metadata["variants"] = [str(variant.value) for variant in node.children]
            placed.extend(node.children)
            node.children = []
        placed.append(node)
    body[:] = placed


def variant_example(variant: RecordSymbol, name: str | None = None) -> str:
    """Write a variant as a program does, with each field."""
    return " ".join(
        filter(
            None, (name or variant.name, "{ " + ", ".join(f"{field}: ..." for field in _field_names(variant)) + " }")
        )
    )


def _field_names(variant: RecordSymbol) -> list[str]:
    """The names are known before the fields have a type."""
    assert isinstance(variant.declaration, ASTNode)
    return [field.value.name for field in variant.declaration.children]


def has_fields(variant: RecordSymbol) -> bool:
    assert isinstance(variant.declaration, ASTNode)
    return bool(variant.declaration.children)


class EnumAnalyzerMixin(AnalyzerBase):
    def _record_codegen_name(self, node: ASTNode) -> str:
        """Name a record for code generation. Specializations split names at ".", so a variant cannot have one."""
        return qualified_codegen_name(self._module_namespace, str(node.value).replace(".", "::"))  # type: ignore[attr-defined]

    def _predeclare_enums(self) -> None:
        for node in self._ast.get("body", []):
            if node.type != ASTType.ENUM_DECLARATION:
                continue
            if self.current_scope.contains_local(node.value):
                self._raise_error(f"Enum '{node.value}' already declared", node, code="E0360")
            symbol = EnumSymbol(
                node.value,
                SemanticType(node.value),
                type_parameters=node.metadata.get("type_parameters", ()),
                type_parameter_bounds=node.metadata.get("type_parameter_bounds", ()),
                declaration=node,
                codegen_name=qualified_codegen_name(self._module_namespace, node.value),  # type: ignore[attr-defined]
            )
            symbol.type = symbol.applied(())
            for name in node.metadata["variants"]:
                record = self.current_scope.lookup(name)
                assert isinstance(record, RecordSymbol)
                record.enum = symbol
                symbol.variants[name.rsplit(".", 1)[1]] = record
            self.current_scope.define(node.value, symbol)

    def _visit_EnumDeclaration(self, node: ASTNode) -> ASTNode:
        symbol = self.current_scope.lookup(node.value)
        if not isinstance(symbol, EnumSymbol) or symbol.declaration is not node:
            self._raise_error("Enum declarations require module scope", node, code="E0371")
        self._record_type(node, symbol.type)
        for variant in symbol.variants.values():
            self._reject_hidden_parameters(variant)  # type: ignore[attr-defined]
            for field in variant.fields.values():
                if self._grows_without_end(field.type):
                    field.type = UnknownType("endless type")  # the later stages would follow it for ever
                    self._raise_error(
                        f"The type of field '{field.name}' of '{variant.name}' has no end",
                        node,
                        code="E0379",
                        note="Each level of the value needs a larger type than the level above it",
                        help=f"Use the type parameters of '{symbol.name}' as they are",
                    )
        return node

    def _grows_without_end(self, kind: SemanticType) -> bool:
        pending = [kind]
        seen: set[SemanticType] = set()
        while pending:
            part = pending.pop()
            if part in seen or isinstance(part, UnknownType):
                continue
            if too_deep_to_specialize(part):
                return True
            seen.add(part)
            if isinstance(part, EnumType):
                pending.extend(kind for name in part.variants() for kind in part.fields(name).values())
            pending.extend(self._record_field_types(part))  # type: ignore[attr-defined]
            pending.extend(item for item in component_types(part) if item != part)  # type: ignore[misc]
        return False

    def _reject_variant_type(self, symbol: object, node: ASTNode | None) -> None:
        if isinstance(symbol, RecordSymbol) and symbol.enum:
            self._raise_error(
                f"'{symbol.name}' is a variant, not a type",
                node,
                TypeMismatchError,
                code="E0300",
                help=f"Use the type `{symbol.enum.name}`, and `match` to select a variant",
            )

    def _reject_record_literal_name(self, symbol: object, node: ASTNode) -> None:
        """Explain a name that no record literal can build."""
        name = str(node.value)
        if isinstance(symbol, EnumSymbol):
            example = next((item for item in symbol.variants.values() if has_fields(item)), None)
            self._raise_error(
                f"'{name}' is an enum: a value needs one of its variants",
                node,
                TypeMismatchError,
                code="E0300",
                note=f"Variants are {', '.join(symbol.variants)}",
                help=f"Write `{variant_example(example)}`" if example else None,
            )
        owner, _, variant = name.rpartition(".")
        if isinstance(enum := self.current_scope.lookup(owner), EnumSymbol):
            self._reject_unknown_variant(enum, variant, node)

    def _reject_unknown_variant(self, enum: EnumSymbol, name: str, node: ASTNode) -> None:
        self._raise_error(
            f"Enum '{enum.name}' has no variant '{name}'",
            node,
            code="E0362",
            help=f"Variants are {', '.join(enum.variants)}",
        )

    def _check_variant_literal(self, variant: RecordSymbol, node: ASTNode) -> None:
        """Require braces for a variant with fields, and none for a plain name."""
        plain = "without_fields" in node.metadata
        if plain and has_fields(variant):
            self._raise_error(
                f"Variant '{variant.name}' has fields",
                node,
                code="E0302",
                help=f"Write `{node.value} {variant_example(variant).split(' ', 1)[1]}`",
            )
        if not plain and not has_fields(variant):
            self._reject_fields(variant, str(node.value), node)
        for field in node.children:
            if field.type == ASTType.SPREAD_EXPRESSION:
                self._raise_error(
                    f"Variant '{variant.name}' takes no spread: the variant of a value is known only in a match",
                    field,
                    TypeMismatchError,
                    code="E0300",
                    help="Write each field",
                )

    def _reject_fields(self, variant: RecordSymbol, path: str, node: ASTNode) -> None:
        self._raise_error(f"Variant '{variant.name}' has no fields", node, code="E0308", help=f"Write `{path}` alone")

    def _expected_variant_arguments(
        self, expected: SemanticType | None, variant: RecordSymbol, node: ASTNode
    ) -> dict[str, SemanticType]:
        """Return the type arguments that the context already gives to a variant."""
        enum = variant.enum
        assert enum is not None
        if isinstance(expected, OptionType):
            expected = expected.inner
        members = expected.members if isinstance(expected, UnionType) else (expected,)
        fitting = [member for member in members if isinstance(member, EnumType) and member.symbol is enum]
        if len(fitting) != 1:
            return {}
        kind = without_call_parameters(fitting[0])
        assert isinstance(kind, EnumType)
        solution = variant.solve(kind.arguments)
        if solution is None:
            if not any(isinstance(part, (TypeParameterType, UnknownType)) for part in component_types(kind)):
                self._reject_other_result(variant, node, kind)  # type: ignore[attr-defined]
            return {}
        return {
            name: argument
            for name, argument in solution.parameters.items()
            if not is_open(argument) and not any(part.name in solution.parts for part in component_types(argument))  # type: ignore[attr-defined]
        }

    def _open_variant_parameters(self, variant: RecordSymbol, bindings: dict[str, SemanticType], node: ASTNode) -> None:
        """Leave the type parameters that nothing gives open, as those of `[]`."""
        self._fill_unused_arguments(variant, bindings)  # type: ignore[attr-defined]
        for name in variant.type_parameters:
            kind = bindings.get(name, UNKNOWN)
            if isinstance(kind, UnknownType) and not is_open(kind):
                self._require_known(kind)
                bindings[name] = OpenType("variant requires context")
        if any(map(is_open, bindings.values())):
            self._empty_literals.append(node)

    def _visit_variant_access(self, node: ASTNode, enum: EnumSymbol, member: ASTNode, path: str) -> ASTNode:
        """Turn ``Enum.Variant`` into the record literal of a variant without fields, in place."""
        name = str(member.value)
        if name not in enum.variants:
            self._reject_unknown_variant(enum, name, member)
        if member.type == ASTType.CALL_EXPRESSION and not has_fields(enum.variants[name]):
            self._reject_fields(enum.variants[name], f"{path}.{name}", node)
        if member.type == ASTType.CALL_EXPRESSION:
            self._raise_error(
                f"Variant '{enum.name}.{name}' is built with braces",
                member,
                code="E0302",
                help=f"Write `{variant_example(enum.variants[name], f'{path}.{name}')}`",
            )
        metadata = {"without_fields": True}
        if "type_arguments" in node.metadata:
            metadata["type_arguments"] = node.metadata.pop("type_arguments")
        if member.children:  # `Shape.Empty.to_string()` calls a method of the value.
            receiver = ASTNode(ASTType.RECORD_LITERAL, f"{path}.{name}", token=node.token, metadata=metadata)
            node.value = f"__variant_{member.token.line}_{member.token.column}"
            node.children = member.children
            node.metadata["junction_receiver_expression"] = receiver
            return self.visit(node)  # type: ignore[attr-defined]
        node.type = ASTType.RECORD_LITERAL
        node.value = f"{path}.{name}"
        node.children = []
        node.metadata.update(metadata)
        return self._visit_RecordLiteral(node)  # type: ignore[attr-defined]


__all__ = ["EnumAnalyzerMixin", "has_fields", "hoist_variants", "variant_example"]
