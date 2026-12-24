"""Propagate Result errors through a suspended CPS continuation."""

from llvmlite import ir


class ResultCPSCodegenMixin:
    def _emit_cps_error(self, error, error_type):
        """Leave the current function with an owned error: to the enclosing `catch`, or as the result."""
        function, cleanup, parent_frame = self._cps_error_exit
        return_type = self._cps_return_type
        error = self._widen_error(error, error_type, return_type.error)
        tracked = self._save_managed_tracking()
        if self._cps_catch is not None:
            self._cps_catch(error, parent_frame)
        else:
            propagated = ir.Constant(self._llvm_type(return_type), None)
            propagated = self._builder.insert_value(propagated, ir.Constant(ir.IntType(8), 0), 0)
            propagated = self._builder.insert_value(propagated, error, 2)
            self._emit_cps_sequence_return(propagated, None, cleanup, parent_frame, function.function_type.return_type)
        self._restore_managed_tracking(tracked)
