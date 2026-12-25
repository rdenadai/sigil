"""Lowering of the checks that a contract adds, which `src/analyzer/contracts` writes as assert statements."""

from collections.abc import Callable
from typing import Any

from llvmlite import ir  # type: ignore[import-untyped]

from src.analyzer.contracts.loops import checks_of
from src.analyzer.contracts.lowering import only_compares
from src.analyzer.types import BOOL, BYTE, CHAR, FLOAT32, FLOAT64, INT8, INT32, INT64, STRING
from src.parser.schema import ASTNode, ASTType

TEXT = ir.IntType(8).as_pointer()
# Values of these types compare without a call of a function that can stop the program.
_READY = (BOOL, BYTE, CHAR, INT8, INT32, INT64, FLOAT32, FLOAT64, STRING)


def place_of(node: ASTNode) -> str:
    return f"{node.token.filename}:{node.token.line}:{node.token.column}"


def split_contract(constructor: ASTNode) -> tuple[list[ASTNode], ASTNode]:
    """Return the checks at the start of a constructor, and the constructor without them."""
    checks = [child for child in constructor.children if "contract" in child.metadata]
    rest = constructor.children[len(checks) :]
    return checks, ASTNode(constructor.type, constructor.value, rest, constructor.token, constructor.metadata)


def called_from(call: ASTNode | None, checks: list[ASTNode]) -> list[ASTNode]:
    """Return the checks of a constructor for a place inside another one, where no call runs them."""
    place = None if call is None or call.token is None else place_of(call)
    return [
        ASTNode(check.type, check.value, check.children, check.token, {**check.metadata, "called_from": place})
        for check in checks
    ]


class ContractCodegenMixin:
    def _contract_runtime(self: Any, name: str, returns: ir.Type, *parameters: ir.Type) -> ir.Function:
        return self.module.globals.get(name) or ir.Function(
            self.module, ir.FunctionType(returns, parameters), name=name
        )

    def _emit_contract_call(self: Any, node: ASTNode) -> None:
        """Tell the function that a call starts, which has a `requires`, where the call is."""
        if node.token is not None:
            mark = self._contract_runtime("sigil_contract_call", ir.VoidType(), TEXT)
            self._builder.call(mark, (self._emit_string(place_of(node)),))

    def _loop_check_can_stop(self: Any, node: ASTNode) -> bool:
        condition = node.children[0]
        ready, pending = set(), [condition]
        while pending:
            part = pending.pop()
            pending.extend(part.children)
            if part.type == ASTType.IDENTIFIER and self._node_semantic_type(part) in _READY:
                ready.add(part.value)
        return not only_compares(condition, ready)

    def _emit_loop_checks(self: Any, loop: ASTNode, *, value: ir.Value | bool = True) -> None:
        """Check the contract of a loop before its test. `value` tells whether its variable has a value."""
        for check in checks_of(loop):
            after = None
            if value is not True and check.metadata["names_variable"]:
                if value is False:
                    continue
                checked = self._builder.function.append_basic_block("loop_contract")
                after = self._builder.function.append_basic_block("loop_contract_done")
                self._builder.cbranch(value, checked, after)
                self._builder.position_at_end(checked)
            self._emit_assert(check)
            self._drain_expression_temporaries()
            if after is not None:
                self._builder.branch(after)
                self._builder.position_at_end(after)

    def _emit_range_checks(self: Any, loop: ASTNode, cursor: ir.Value, slot: ir.Value) -> None:
        """Check the contract of a loop over a range, where its variable is the next value, if its type has it."""
        if not checks_of(loop):
            return
        narrow = slot.type.pointee
        value = cursor
        fits: ir.Value | bool = True
        if cursor.type != narrow:
            value = self._builder.trunc(cursor, narrow)
            extended = getattr(self._builder, "zext" if self._node_semantic_type(loop.value[0]) == BYTE else "sext")
            fits = self._builder.icmp_signed("==", extended(value, cursor.type), cursor)
        self._builder.store(value, slot)
        self._emit_loop_checks(loop, value=fits)

    def _emit_in_clause(self: Any, clause: ASTNode, can_stop: bool, emit: Callable[[], ir.Value]) -> ir.Value:
        """Emit code of a clause, and let the report of a stop in it name the clause."""
        if not can_stop:
            return emit()
        enter = self._contract_runtime("sigil_contract_enter", TEXT, TEXT)
        text = f"{clause.metadata['source_text']}\n  --> {place_of(clause)}"
        outer = self._builder.call(enter, (self._emit_string(text),))
        value = emit()
        self._builder.call(self._contract_runtime("sigil_contract_leave", ir.VoidType(), TEXT), (outer,))
        return value

    def _emit_measure(self: Any, node: ASTNode) -> ir.Value:
        """Emit the value of a `decreases` that the loop keeps."""
        if "proven_check" in node.metadata:
            return ir.Constant(ir.IntType(64), 0)  # Nothing reads it.
        clause = node.metadata["measures"]
        return self._emit_in_clause(clause, self._loop_check_can_stop(node), lambda: self._emit_cast_expression(node))

    def _emit_contract_check(self: Any, node: ASTNode) -> None:
        if "proven_check" in node.metadata:
            return
        clause = node.metadata["contract"]
        function = self._builder.function
        # In a function with a `requires`, the place of the call that runs it.
        calls: dict[ir.Function, ir.Value] = self.__dict__.setdefault("_contract_calls", {})
        if "called_from" in node.metadata:
            place = node.metadata["called_from"]
            calls[function] = ir.Constant(TEXT, None) if place is None else self._static_string(place)
        elif node.metadata.get("takes_call"):
            take = self._contract_runtime("sigil_contract_take_call", TEXT)
            calls[function] = self._builder.call(take, (), name="contract_call")
        text = clause.metadata["source_text"]
        can_stop = clause.metadata["can_stop"] if "can_stop" in clause.metadata else self._loop_check_can_stop(node)
        holds = self._emit_in_clause(clause, can_stop, lambda: self._emit_expression(node.children[0], BOOL))
        failed = function.append_basic_block("contract_failed")
        kept = function.append_basic_block("contract_kept")
        self._builder.cbranch(holds, kept, failed)
        self._builder.position_at_end(failed)
        if message := clause.metadata.get("message"):
            text = f"{text}: {message}"
        place = calls.get(function) if clause.value != "ensures" else None
        fail = self._contract_runtime("sigil_contract_fail", ir.VoidType(), TEXT, TEXT, TEXT, TEXT)
        blame = (
            clause.metadata.get("blame")
            or {"requires": "caller", "ensures": "function", "invariant": "record literal", "where": "conversion"}[
                clause.value
            ]
        )
        self._builder.call(
            fail,
            (
                self._emit_string(f"{text}\n  --> {place_of(clause)}"),
                self._emit_string(
                    {"requires": "caller", "decreases": "caller", "where": "value"}.get(clause.value, "literal")
                ),
                place if place is not None else ir.Constant(TEXT, None),
                self._emit_string(blame),
            ),
        )
        self._builder.unreachable()
        self._builder.position_at_end(kept)
