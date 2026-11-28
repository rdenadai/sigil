"""Propagate Result errors through a suspended CPS continuation."""

from llvmlite import ir

from src.analyzer.types import ResultType
from src.parser.schema import ASTNode, ASTType


def result_catch_parts(protected: ASTNode) -> tuple[int, ASTNode, list[ASTNode], list[ASTNode], list[ASTNode]] | None:
    if protected.type != ASTType.TRY_STATEMENT:
        return None
    try_index = next(
        (
            index
            for index, statement in enumerate(protected.value)
            if statement.type in {ASTType.VARIABLE_DECLARATION, ASTType.CONSTANT_DECLARATION}
            and statement.children
            and statement.children[0].type == ASTType.TRY_EXPRESSION
        ),
        None,
    )
    if try_index is None:
        return None
    catches = [child for child in protected.children if child.type == ASTType.CATCH_CLAUSE]
    finalizers = [child for child in protected.children if child.type == ASTType.FINALLY_CLAUSE]
    return try_index, protected.value[try_index], protected.value[try_index + 1 :], catches, finalizers


class ResultCPSCodegenMixin:
    def _cps_try_payload_supported(self, source, target):
        if source == target:
            return True
        original = self._llvm_type(source)
        widened = self._llvm_type(target)
        return isinstance(original, ir.IntType) and isinstance(widened, ir.IntType) and original.width < widened.width

    def _emit_cps_try_stage(
        self, statement, remaining, function, on_fallthrough, cleanup, parent_frame, on_break, on_continue=None
    ):
        source = statement.children[0].children[0]
        source_type = self._node_semantic_type(source)
        return_type = self._cps_return_type
        assert isinstance(source_type, ResultType) and isinstance(return_type, ResultType)
        value = self._emit_expression(source)
        tag = self._builder.extract_value(value, 0, name="effect_try_tag")
        success = self._builder.function.append_basic_block("effect_try_success")
        failed = self._builder.function.append_basic_block("effect_try_error")
        self._builder.cbranch(self._builder.icmp_unsigned("==", tag, ir.Constant(ir.IntType(8), 1)), success, failed)
        tracked = self._save_managed_tracking()

        self._builder.position_at_end(failed)
        error = self._builder.extract_value(value, 2)
        error = self._coerce_option_payload(error, return_type.error, source_type=source_type.error)
        self._retain_managed(error, return_type.error)
        propagated = ir.Constant(self._llvm_type(return_type), None)
        propagated = self._builder.insert_value(propagated, ir.Constant(ir.IntType(8), 0), 0)
        propagated = self._builder.insert_value(propagated, error, 2)
        self._emit_cps_sequence_return(propagated, None, cleanup, parent_frame, function.function_type.return_type)

        self._builder.position_at_end(success)
        self._restore_managed_tracking(tracked)
        payload = self._builder.extract_value(value, 1)
        semantic_type = self._node_semantic_type(statement)
        payload = self._coerce_option_payload(payload, semantic_type, source_type=source_type.success)
        self._retain_managed(payload, semantic_type)
        slot = self._entry_alloca(payload.type, statement.value.name)
        self._builder.store(payload, slot)
        self._locals[statement.value.name] = slot
        self._local_semantic_types[statement.value.name] = semantic_type
        self._track_managed_local(slot, semantic_type)
        self._emit_cps_sequence(
            remaining,
            function,
            on_fallthrough,
            cleanup=cleanup,
            parent_frame=parent_frame,
            on_break=on_break,
            on_continue=on_continue,
        )
