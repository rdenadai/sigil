"""Lowering of the checks that a contract adds, which `src/analyzer/contracts` writes as assert statements."""

from typing import Any

from llvmlite import ir  # type: ignore[import-untyped]

from src.analyzer.types import BOOL
from src.parser.schema import ASTNode

TEXT = ir.IntType(8).as_pointer()


def place_of(node: ASTNode) -> str:
    return f"{node.token.filename}:{node.token.line}:{node.token.column}"


def split_contract(constructor: ASTNode) -> tuple[list[ASTNode], ASTNode]:
    """Return the checks at the start of a constructor, and the constructor without them."""
    checks = [child for child in constructor.children if "contract" in child.metadata]
    rest = constructor.children[len(checks) :]
    return checks, ASTNode(constructor.type, constructor.value, rest, constructor.token, constructor.metadata)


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

    def _emit_contract_check(self: Any, node: ASTNode) -> None:
        clause = node.metadata["contract"]
        function = self._builder.function
        # In a function with a `requires`, the place of the call that runs it.
        calls: dict[ir.Function, ir.Value] = self.__dict__.setdefault("_contract_calls", {})
        if node.metadata.get("takes_call"):
            take = self._contract_runtime("sigil_contract_take_call", TEXT)
            calls[function] = self._builder.call(take, (), name="contract_call")
        text = clause.metadata["source_text"]
        outer = None
        if clause.metadata["can_stop"]:
            enter = self._contract_runtime("sigil_contract_enter", TEXT, TEXT)
            outer = self._builder.call(enter, (self._emit_string(f"{text}\n  --> {place_of(clause)}"),))
        holds = self._emit_expression(node.children[0], BOOL)
        if outer is not None:
            self._builder.call(self._contract_runtime("sigil_contract_leave", ir.VoidType(), TEXT), (outer,))
        failed = function.append_basic_block("contract_failed")
        kept = function.append_basic_block("contract_kept")
        self._builder.cbranch(holds, kept, failed)
        self._builder.position_at_end(failed)
        if message := clause.metadata.get("message"):
            text = f"{text}: {message}"
        place = calls.get(function) if clause.value != "ensures" else None
        fail = self._contract_runtime("sigil_contract_fail", ir.VoidType(), TEXT, TEXT, TEXT, TEXT)
        blame = {"requires": "caller", "ensures": "function", "invariant": "record literal", "where": "conversion"}[
            clause.value
        ]
        self._builder.call(
            fail,
            (
                self._emit_string(f"{text}\n  --> {place_of(clause)}"),
                self._emit_string({"requires": "caller", "where": "value"}.get(clause.value, "literal")),
                place if place is not None else ir.Constant(TEXT, None),
                self._emit_string(blame),
            ),
        )
        self._builder.unreachable()
        self._builder.position_at_end(kept)
