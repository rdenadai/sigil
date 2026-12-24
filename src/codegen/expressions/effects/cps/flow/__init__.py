"""Entry points that lower a function with effects in stages."""

from .sequences import SequenceCPSCodegenMixin
from .normalize import NormalizeCPSCodegenMixin


class LinearCPSCodegenMixin(SequenceCPSCodegenMixin, NormalizeCPSCodegenMixin):
    def _cps_enter_runtime_scope(self):
        names = ("_set_locals", "_map_locals", "_class_locals", "_closure_locals", "_loop_targets")
        saved = {name: getattr(self, name, None) for name in names}
        for name in names:
            setattr(self, name, {} if name == "_closure_locals" else [])
        return saved

    def _cps_leave_runtime_scope(self, saved):
        for name, value in saved.items():
            if value is None:
                delattr(self, name)
            else:
                setattr(self, name, value)

    def _emit_linear_cps_entry(self, node, function, signature, argument_offset=1):
        return self._emit_sequence_cps_entry(
            node, function, signature, argument_offset
        ) or self._emit_normalized_cps_entry(node, function, signature, argument_offset)
