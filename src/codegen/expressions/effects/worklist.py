"""Deferred traversal for generated effect frame callbacks."""

from llvmlite import ir

CLONE = "clone"
RELEASE = "release"
# Hold the frame in a new parent, and clone it with a parent that is cloned.
SHARE = "share"


class FrameWorklistCodegenMixin:
    """Report frame children to the runtime instead of visiting them recursively."""

    def _emit_cps_frame_actions(self, actions, emit_immediate=None):
        """Defer frame actions in declaration order.

        ``actions`` holds ``(value, slot, action)`` triples. A clone or a
        share reads the source frame from ``slot`` and replaces it there; ``slot`` is ``None``
        for releases. The runtime operation that invoked the callback finishes
        the deferred work before it returns, so depth never grows with the
        frame chain and no other operation observes a partial graph.
        """
        pointer = ir.IntType(8).as_pointer()
        builder = self._builder
        for value, slot, action in actions:
            argument, argument_type = (slot, pointer.as_pointer()) if action != RELEASE else (value, pointer)
            name = f"sigil_effect_frame_defer_{action}"
            runtime = self.module.globals.get(name) or ir.Function(
                self.module, ir.FunctionType(ir.VoidType(), (argument_type,)), name=name
            )
            if argument.type != argument_type:
                argument = builder.bitcast(argument, argument_type)
            builder.call(runtime, (argument,))
        if emit_immediate is not None:
            emit_immediate()
