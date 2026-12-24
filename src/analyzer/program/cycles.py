"""Records and classes that contain themselves."""

from __future__ import annotations

from itertools import chain

from src.analyzer.base import AnalyzerBase
from src.analyzer.symbols import ClassSymbol, RecordSymbol, persistent_arguments
from src.analyzer.types import (
    ArrayType,
    CollectionType,
    ClassType,
    GenericType,
    IteratorType,
    RecordType,
    MapType,
    OptionType,
    ResultType,
    SemanticType,
    TupleType,
    UnionType,
    is_json,
)
from src.analyzer.type_parts import too_deep_to_specialize
from src.parser.schema import ASTNode, ASTType


class TypeCycleMixin(AnalyzerBase):
    """Rejects a type whose values, or whose copies, would have no end."""

    def _validate_record_cycles(self) -> None:
        records: dict[str, RecordSymbol] = {}
        unique_records: dict[int, RecordSymbol] = {}
        for name, symbol in self.current_scope.symbols.items():
            if isinstance(symbol, RecordSymbol):
                records[name] = symbol
                records[symbol.codegen_name or name] = symbol
                unique_records[id(symbol)] = symbol
        nodes = {node.value: node for node in self._ast.get("body", []) if node.type == ASTType.RECORD_DECLARATION}
        for symbol in unique_records.values():
            if symbol.codegen_name and symbol.declaration is not None:
                nodes[symbol.codegen_name] = symbol.declaration

        finite: set[SemanticType] = set()

        def record_name(semantic_type: SemanticType) -> str | None:
            if isinstance(semantic_type, RecordType):
                return semantic_type.name
            if isinstance(semantic_type, GenericType) and isinstance(semantic_type.base, RecordType):
                return semantic_type.base.name
            return None

        def visit_record(record_type: SemanticType, path: tuple[SemanticType, ...], node: ASTNode) -> None:
            name = record_name(record_type)
            if name is None:
                return
            ancestors = [ancestor for ancestor in path if record_name(ancestor) == name]
            if record_type in ancestors or too_deep_to_specialize(record_type):
                self._raise_error(f"Recursive record field involving '{name}'", node, code="E0379")
            symbol = records.get(name)
            if symbol is None or record_type in finite:
                return
            bindings = (
                dict(zip(symbol.type_parameters, record_type.arguments, strict=True))
                if isinstance(record_type, GenericType)
                else {}
            )
            next_path = (*path, record_type)
            for field in symbol.fields.values():
                visit_type(self._substitute_type(field.type, bindings), next_path, node)
            finite.add(record_type)

        def visit_type(semantic_type: SemanticType, path: tuple[SemanticType, ...], node: ASTNode) -> None:
            if is_json(semantic_type):
                return
            if record_name(semantic_type) is not None:
                visit_record(semantic_type, path, node)
                return
            if isinstance(semantic_type, (ArrayType, CollectionType, IteratorType, OptionType)):
                nested = semantic_type.element if hasattr(semantic_type, "element") else semantic_type.inner
                visit_type(nested, path, node)
            elif isinstance(semantic_type, ResultType):
                visit_type(semantic_type.success, path, node)
                visit_type(semantic_type.error, path, node)
            elif isinstance(semantic_type, MapType):
                visit_type(semantic_type.key, path, node)
                visit_type(semantic_type.value, path, node)
            elif isinstance(semantic_type, TupleType):
                for element in semantic_type.elements:
                    visit_type(element, path, node)
            elif isinstance(semantic_type, UnionType):
                for member in semantic_type.members:
                    visit_type(member, path, node)
            else:
                for argument in persistent_arguments(semantic_type) or ():
                    visit_type(argument, path, node)

        for symbol in unique_records.values():
            node = symbol.declaration or nodes[symbol.name]
            visit_record(symbol.type, (), node)

    def _check_copies_end(self, semantic_type: SemanticType | None, value: ASTNode, node: ASTNode) -> None:
        """Reject a collection whose frozen copies could have no end; ``node`` gets the error."""
        if isinstance(semantic_type, TupleType) and (direct := value.metadata.get("direct_elements")):
            # No tuple keeps these elements, so nothing copies them.
            semantic_type = TupleType(semantic_type.elements[direct:])
        if (
            isinstance(semantic_type, (ArrayType, CollectionType, MapType, TupleType, IteratorType))
            and semantic_type not in self._finite_copies
        ):
            self._validate_class_field_cycles((semantic_type,), node)
            self._finite_copies.add(semantic_type)

    def _validate_class_field_cycles(self, roots: tuple[SemanticType, ...], node: ASTNode) -> None:
        """Reject class graphs without a finite snapshot.

        Lists, sets, maps and arrays hold objects themselves, so a class may contain a
        list of its own type. Tuples and records store frozen copies: `frozen` is true
        below them, and a class that reaches itself there is an error.
        """
        classes: dict[str, ClassSymbol] = {}
        records: dict[str, RecordSymbol] = {}
        # A value of an imported type can arrive without an import of its name.
        for name, symbol in chain(
            *(module.codegen_symbols.items() for module in self.modules.values()), self.current_scope.symbols.items()
        ):
            if isinstance(symbol, ClassSymbol):
                classes[name] = classes[symbol.codegen_name or name] = symbol
            elif isinstance(symbol, RecordSymbol):
                records[name] = records[symbol.codegen_name or name] = symbol

        finite: set[tuple[SemanticType, bool]] = set()

        def visit_class(class_type: SemanticType, path: tuple[tuple[SemanticType, bool], ...], frozen: bool) -> None:
            if isinstance(class_type, ClassType):
                name = class_type.name
            else:
                assert isinstance(class_type, GenericType) and isinstance(class_type.base, ClassType)
                name = class_type.base.name
            if (frozen and (class_type, True) in path) or too_deep_to_specialize(class_type):
                self._raise_error(f"Recursive class field involving '{name}'", node, code="E0379")
            if (held := persistent_arguments(class_type)) is not None:
                # Its nodes refer only to older nodes, so a copy ends when the copies of its elements do.
                for argument in held:
                    visit_type(argument, path, frozen)
                return
            symbol = classes.get(name)
            if symbol is None or (class_type, frozen) in finite or (class_type, frozen) in path:
                return
            next_path = (*path, (class_type, frozen))
            for owner_name in (name, *symbol.mro[1:]):
                owner = classes.get(owner_name) or symbol.base_symbols.get(owner_name)
                if owner is None:
                    continue
                bindings = (
                    self._base_type_bindings(symbol, owner_name, class_type)
                    if owner_name != name
                    else (
                        dict(zip(symbol.type_parameters, class_type.arguments, strict=True))
                        if isinstance(class_type, GenericType)
                        else {}
                    )
                )
                for attribute in owner.attributes.values():
                    field_type = self._substitute_type(attribute.type, bindings)
                    visit_type(field_type, next_path, frozen)
            finite.add((class_type, frozen))

        def visit_record(
            name: str, bindings: dict[str, SemanticType], path: tuple[tuple[SemanticType, bool], ...]
        ) -> None:
            symbol = records.get(name)
            if symbol is None:
                return
            record_type: SemanticType = (
                GenericType(symbol.type, tuple(bindings[parameter] for parameter in symbol.type_parameters))
                if bindings
                else RecordType(name)
            )
            if (record_type, True) in path or too_deep_to_specialize(record_type):
                self._raise_error(f"Recursive record field involving '{name}'", node, code="E0379")
            if (record_type, True) in finite:
                return
            next_path = (*path, (record_type, True))
            for field in symbol.fields.values():
                field_type = self._substitute_type(field.type, bindings)
                visit_type(field_type, next_path, True)
            finite.add((record_type, True))

        def visit_type(semantic_type: SemanticType, path: tuple[tuple[SemanticType, bool], ...], frozen: bool) -> None:
            if is_json(semantic_type):
                return
            if isinstance(semantic_type, ClassType):
                visit_class(semantic_type, path, frozen)
                return
            if isinstance(semantic_type, GenericType):
                if isinstance(semantic_type.base, ClassType):
                    visit_class(semantic_type, path, frozen)
                    return
                if isinstance(semantic_type.base, RecordType):
                    symbol = records.get(semantic_type.base.name)
                    bindings = (
                        dict(zip(symbol.type_parameters, semantic_type.arguments, strict=True))
                        if symbol is not None
                        else {}
                    )
                    visit_record(semantic_type.base.name, bindings, path)
                    return
            if isinstance(semantic_type, RecordType):
                visit_record(semantic_type.name, {}, path)
                return
            if isinstance(semantic_type, (ArrayType, CollectionType, IteratorType, OptionType)):
                nested = semantic_type.element if hasattr(semantic_type, "element") else semantic_type.inner
                visit_type(nested, path, frozen)
            elif isinstance(semantic_type, ResultType):
                visit_type(semantic_type.success, path, frozen)
                visit_type(semantic_type.error, path, frozen)
            elif isinstance(semantic_type, MapType):
                visit_type(semantic_type.key, path, frozen)
                visit_type(semantic_type.value, path, frozen)
            elif isinstance(semantic_type, TupleType):
                for element in semantic_type.elements:
                    visit_type(element, path, True)
            elif isinstance(semantic_type, UnionType):
                for member in semantic_type.members:
                    visit_type(member, path, frozen)

        for root in roots:
            visit_type(root, (), False)


__all__ = ["TypeCycleMixin"]
