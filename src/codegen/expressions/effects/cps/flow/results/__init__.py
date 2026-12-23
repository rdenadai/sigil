"""Propagate Result errors through a suspended CPS continuation."""

from llvmlite import ir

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
    def _emit_cps_error(self, error, error_type):
        """Leave the current function with an owned error: to the enclosing `catch`, or as the result."""
        function, cleanup, parent_frame = self._cps_error_exit
        return_type = self._cps_return_type
        error = self._coerce_option_payload(error, return_type.error, source_type=error_type)
        tracked = self._save_managed_tracking()
        if self._cps_catch is not None:
            self._cps_catch(error, parent_frame)
        else:
            propagated = ir.Constant(self._llvm_type(return_type), None)
            propagated = self._builder.insert_value(propagated, ir.Constant(ir.IntType(8), 0), 0)
            propagated = self._builder.insert_value(propagated, error, 2)
            self._emit_cps_sequence_return(propagated, None, cleanup, parent_frame, function.function_type.return_type)
        self._restore_managed_tracking(tracked)
