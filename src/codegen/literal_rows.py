"""Long collection literals whose elements differ only in their constants.

LLVM needs much more than linear time for a block with thousands of calls. The constants go in read-only columns, and a
loop builds one element from each row with the code that a single element has. Elements of a few forms, as `None` beside
strings, have a block each in the loop.
"""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from typing import Any

from llvmlite import ir  # type: ignore[import-untyped]

from src.analyzer.types import BOOL, SemanticType
from src.lexer.scanners import decode_char_literal, decode_string_value
from src.lexer.token import TokenOperator
from src.parser.schema import ASTNode, ASTType

LONG_LITERAL = 64
ROW_LEAVES = "row_leaves"
_MOST_FORMS = 32  # More forms than this would make a long block again.
_COUNT = ir.IntType(64)
_SCALARS = (ir.IntType, ir.FloatType, ir.DoubleType)
_NUMBERS = {
    ASTType.INTEGER_LITERAL,
    ASTType.BYTE_LITERAL,
    ASTType.CHAR_LITERAL,
    ASTType.BOOLEAN_LITERAL,
    ASTType.FLOAT_LITERAL,
}
_AGGREGATES = {
    ASTType.RECORD_LITERAL,
    ASTType.NAMED_ARGUMENT,
    ASTType.TUPLE_LITERAL,
    ASTType.ARRAY_LITERAL,
    ASTType.LIST_LITERAL,
    ASTType.SET_LITERAL,
    ASTType.MAP_LITERAL,
    ASTType.MAP_ENTRY,
    ASTType.NONE_LITERAL,
}


@dataclass(frozen=True)
class LiteralRows:
    """The elements of a literal in memory: ``data`` has one pointer for each column, ``owned`` those to release."""

    count: ir.Constant
    data: list[ir.Value]
    owned: list[tuple[ir.Value, SemanticType]]


@dataclass(frozen=True)
class _Templates:
    """An element of each form. With more than one, columns tell the form of a row, and its place in that form."""

    nodes: list[ASTNode]
    forms: ir.GlobalVariable | None = None
    places: ir.GlobalVariable | None = None


def _by_column(rows: tuple[Any, ...]) -> list[Any] | tuple[list[Any], ...]:
    """Give the data of collections as the metadata of one has it: a map has its keys and its values."""
    return tuple(map(list, zip(*rows, strict=True))) if isinstance(rows[0], tuple) else list(rows)


def _is_number(node: ASTNode) -> bool:
    return node.type in _NUMBERS or _is_negative(node)


def _is_negative(node: ASTNode) -> bool:
    return (
        node.type == ASTType.UNARY_EXPRESSION
        and node.value == TokenOperator.MINUS
        and node.children[0].type in {ASTType.INTEGER_LITERAL, ASTType.FLOAT_LITERAL}
    )


def _without_widening(node: ASTNode) -> ASTNode:
    """Return the integer literal of a conversion to a wider number, which has the same value."""
    if not node.metadata.get("implicit_conversion"):
        return node
    source = node.children[0]
    number = source.children[0] if _is_negative(source) else source
    return source if number.type == ASTType.INTEGER_LITERAL else node


class LiteralRowsMixin:
    def _emit_literal_rows(self: Any, *columns: tuple[list[ASTNode], SemanticType]) -> LiteralRows | None:
        """Emit the elements of a long literal, or return None when they have to be emitted one by one."""
        count = len(columns[0][0])
        if count < LONG_LITERAL:
            return None
        plans = []
        for nodes, kind in columns:
            numbers = [_without_widening(node) for node in nodes]
            plain = isinstance(self._collection_element_llvm_type(kind), _SCALARS) and all(map(_is_number, numbers))
            plans.append(numbers if plain else self._row_templates(nodes, kind))
        if None in plans:
            return None
        storages: list[ir.Value] = []
        built = []
        for plan, (_, kind) in zip(plans, columns, strict=True):
            element_type = self._collection_element_llvm_type(kind)
            if isinstance(plan, list):
                storages.append(self._row_column(plan, element_type))
            else:
                storages.append(self._entry_alloca(ir.ArrayType(element_type, count), "rows", zero_initialize=False))
                built.append((plan, storages[-1], kind))
        if built:
            for index in self._each_row(count):
                for templates, storage, kind in built:
                    self._emit_row(templates, index, storage, kind)
        owned = [
            (storage, kind)
            for _, storage, kind in built
            if self._managed_runtime(kind, "release") is not None or self._managed_value_needs_traversal(kind)
        ]
        size = ir.Constant(_COUNT, count)
        return LiteralRows(size, [self._void_pointer(storage) for storage in storages], owned)

    def _emit_row(self: Any, templates: _Templates, index: ir.Value, storage: ir.Value, kind: SemanticType) -> None:
        """Build the element of the current row and store it."""
        before = self._row_index
        self._row_index = index
        if len(templates.nodes) == 1:
            self._store_row(templates.nodes[0], index, storage, kind)
        else:
            form = self._load_row(templates.forms, index)
            self._row_index = self._load_row(templates.places, index)
            blocks = [self._builder.append_basic_block("rows_form") for _ in templates.nodes]
            following = self._builder.append_basic_block("rows_next")
            choice = self._builder.switch(form, blocks[0])
            for number, (block, node) in enumerate(zip(blocks, templates.nodes, strict=True)):
                if number:
                    choice.add_case(ir.Constant(_COUNT, number), block)
                self._builder.position_at_end(block)
                self._store_row(node, index, storage, kind)
                self._builder.branch(following)
            self._builder.position_at_end(following)
        self._row_index = before

    def _store_row(self: Any, node: ASTNode, index: ir.Value, storage: ir.Value, kind: SemanticType) -> None:
        value = self._emit_literal_element(node, kind)
        self._forget_expression_temporary(value)
        stored = self._builder.zext(value, ir.IntType(8)) if kind == BOOL else value
        self._builder.store(stored, self._row_pointer(storage, index))

    def _release_literal_rows(self: Any, rows: LiteralRows) -> None:
        if rows.owned:
            for index in self._each_row(rows.count.constant):
                for storage, kind in rows.owned:
                    self._release_managed(self._builder.load(self._row_pointer(storage, index)), kind)

    def _row_templates(self: Any, nodes: list[ASTNode], kind: SemanticType) -> _Templates | None:
        """Return the elements that stand for all others, or None for elements with other code than constants."""
        if self._type_ops_contains_complex(kind):
            return None
        forms: dict[Any, tuple[int, ASTNode, list[list[Any]]]] = {}
        numbers, places = [], []
        for node in nodes:
            leaves: list[Any] = []
            form = self._row_form(node, leaves)
            if form is None or form not in forms and len(forms) == _MOST_FORMS:
                return None
            number, _, rows = forms.setdefault(form, (len(forms), node, []))
            numbers.append(ir.Constant(_COUNT, number))
            places.append(ir.Constant(_COUNT, len(rows)))
            rows.append(leaves)
        found = [self._row_template(node, iter(zip(*rows, strict=True))) for _, node, rows in forms.values()]
        if len(found) == 1:
            return _Templates(found)
        return _Templates(found, self._constant_column(numbers), self._constant_column(places))

    def _row_form(self: Any, node: ASTNode, leaves: list[Any]) -> Any:
        """Describe what is not a constant in an element, and collect its constants. None stands for other code."""
        kind = self._analysis["node_types"].get(id(node))
        if ROW_LEAVES in node.metadata:  # Only the loop around this one knows its value.
            return None
        if node.type == ASTType.STRING_LITERAL or _is_number(node):
            leaves.append(node)
            return (node.children[0] if node.children else node).type, kind
        if node.type not in _AGGREGATES and not node.metadata.get("implicit_conversion"):
            return None
        if (data := node.metadata.get("comptime_data")) is not None:
            if isinstance(data[0] if isinstance(data, tuple) else data, list):  # As the constants of a row above.
                return None
            leaves.append(data)
            return node.type, kind
        parts = tuple(self._row_form(child, leaves) for child in node.children)
        return None if None in parts else (node.type, node.value, kind, parts)

    def _row_template(self: Any, node: ASTNode, leaves: Iterator[tuple[Any, ...]]) -> ASTNode:
        """Copy an element, with the constants of all the rows at the place of each constant."""
        if node.type == ASTType.STRING_LITERAL or _is_number(node):
            kind = (node.children[0] if node.children else node).type
            copy = ASTNode(kind, None, [], node.token, {ROW_LEAVES: next(leaves)})
        else:
            children = [self._row_template(child, leaves) for child in node.children]
            copy = ASTNode(node.type, node.value, children, node.token, dict(node.metadata))
            if "comptime_data" in node.metadata:
                copy.metadata["comptime_data"] = _by_column(next(leaves))
        if (kind := self._analysis["node_types"].get(id(node))) is not None:
            self._analysis["node_types"][self._keep_synthetic_node(copy)] = kind
        return copy

    def _emit_row_leaf(self: Any, node: ASTNode, llvm_type: ir.Type) -> ir.Value:
        """Load the constant of the current row, as the literal at this place would give it."""
        leaves = node.metadata[ROW_LEAVES]
        if node.type != ASTType.STRING_LITERAL:
            return self._load_row(self._row_column(leaves, llvm_type), self._row_index)
        column = self._row_strings([str(leaf.value) for leaf in leaves])
        return self._new_static_string(*self._load_parts(column))

    def _emit_row_data(self: Any, rows: list[bytes], size: int) -> tuple[ir.Value, ir.Value]:
        """Load the scalars of a collection in the current row, and their number."""
        zero = ir.Constant(ir.IntType(32), 0)
        values = [
            ir.Constant.literal_struct(
                [self._scalar_data(data).gep([zero, zero]), ir.Constant(_COUNT, len(data) // size)]
            )
            for data in rows
        ]
        data, count = self._load_parts(self._constant_column(values))
        return data, count

    def _load_parts(self: Any, column: ir.GlobalVariable) -> list[ir.Value]:
        row = self._row_pointer(column, self._row_index)
        zero = ir.Constant(ir.IntType(32), 0)
        parts = range(len(column.type.pointee.element.elements))
        return [self._builder.load(self._builder.gep(row, [zero, ir.Constant(zero.type, part)])) for part in parts]

    def _row_column(self: Any, leaves: Sequence[ASTNode], llvm_type: ir.Type) -> ir.GlobalVariable:
        convert = float if isinstance(llvm_type, (ir.FloatType, ir.DoubleType)) else int
        return self._constant_column([ir.Constant(llvm_type, convert(self._row_number(leaf))) for leaf in leaves])

    def _row_strings(self: Any, texts: list[str]) -> ir.GlobalVariable:
        zero = ir.Constant(ir.IntType(32), 0)
        rows = []
        for text in map(decode_string_value, texts):
            data = text.encode("utf-8")
            start = self._string_data(text).gep([zero, zero])
            sizes = [ir.Constant(_COUNT, len(data)), ir.Constant(_COUNT, len(text))]
            rows.append(ir.Constant.literal_struct([start, *sizes]))
        return self._constant_column(rows)

    def _constant_column(self: Any, values: list[ir.Constant]) -> ir.GlobalVariable:
        storage = ir.ArrayType(values[0].type, len(values))
        column = ir.GlobalVariable(self.module, storage, name=self.module.get_unique_name("literal_rows"))
        column.global_constant = True
        column.linkage = "private"
        column.initializer = ir.Constant(storage, values)
        return column

    def _row_number(self: Any, node: ASTNode) -> int | float:
        if node.type == ASTType.UNARY_EXPRESSION:
            return -self._row_number(node.children[0])
        if node.type == ASTType.CHAR_LITERAL:
            return ord(decode_char_literal(str(node.value)))
        if node.type == ASTType.BOOLEAN_LITERAL:
            return str(node.value).lower() == "true"
        if node.type == ASTType.FLOAT_LITERAL:
            return float(str(node.value).replace("_", ""))
        return self._integer_literal_value(node)

    def _row_pointer(self: Any, storage: ir.Value, index: ir.Value) -> ir.Value:
        return self._builder.gep(storage, [ir.Constant(_COUNT, 0), index], inbounds=True)

    def _load_row(self: Any, column: ir.GlobalVariable, index: ir.Value) -> ir.Value:
        return self._builder.load(self._row_pointer(column, index))

    def _each_row(self: Any, count: int) -> Iterator[ir.Value]:
        """Emit a loop around the code that the caller emits for the one index that this yields."""
        slot = self._entry_alloca(_COUNT, "row", zero_initialize=False)
        self._builder.store(ir.Constant(_COUNT, 0), slot)
        body = self._builder.append_basic_block("rows_body")
        done = self._builder.append_basic_block("rows_done")
        self._builder.branch(body)
        self._builder.position_at_end(body)
        index = self._builder.load(slot, name="row_index")
        yield index
        following = self._builder.add(index, ir.Constant(_COUNT, 1))
        self._builder.store(following, slot)
        self._builder.cbranch(self._builder.icmp_unsigned("<", following, ir.Constant(_COUNT, count)), body, done)
        self._builder.position_at_end(done)
