"""The mixins that lower effects, and the frame of an operation that suspends."""

from llvmlite import ir

from src.codegen.expressions.effects import EffectsCodegenMixin
from src.codegen.expressions.effects.cps import RuntimeCPSCodegenMixin
from src.codegen.expressions.effects.cps.flow import LinearCPSCodegenMixin
from src.codegen.expressions.effects.cps.managed import ManagedCPSCodegenMixin


class EffectStepCodegenMixin(
    LinearCPSCodegenMixin, ManagedCPSCodegenMixin, RuntimeCPSCodegenMixin, EffectsCodegenMixin
):
    def _effect_operation_name(self, effect, operation):
        data = bytearray(f"{effect}.{operation}\0".encode())
        constant = ir.GlobalVariable(
            self.module, ir.ArrayType(ir.IntType(8), len(data)), name=f".sigil.effect.name.{len(self.module.globals)}"
        )
        constant.linkage = "private"
        constant.global_constant = True
        constant.initializer = ir.Constant(constant.type.pointee, data)
        zero = ir.Constant(ir.IntType(32), 0)
        return self._builder.gep(constant, (zero, zero), inbounds=True)

    def _effect_step_request(self, perform, callback, *captures, arguments=(), argument_types=(), capture_types=()):
        pointer = ir.IntType(8).as_pointer()
        fields = (pointer, pointer, *[argument.type for argument in arguments], *[capture.type for capture in captures])
        request_type = self._effect_frame_type(fields)
        source = self._entry_alloca(request_type, "effect.request")
        effect = perform.metadata.get("resolved_effect", perform.value[0])
        operation = self._effect_operation_name(str(effect), str(perform.value[1]))
        request = ir.Constant(request_type, None)
        for index, value in enumerate((operation, self._builder.bitcast(callback, pointer), *arguments, *captures)):
            request = self._builder.insert_value(request, value, index)
        self._builder.store(request, source)
        action_type = ir.FunctionType(ir.VoidType(), (pointer,)).as_pointer()
        retain = release = ir.Constant(action_type, None)
        argument_types = argument_types or (None,) * len(arguments)
        capture_types = capture_types or (None,) * len(captures)
        if self._cps_frame_has_managed_values((*argument_types, *capture_types)):
            fields = (
                (operation, None),
                (callback, None),
                *zip(arguments, argument_types, strict=True),
                *zip(captures, capture_types, strict=True),
            )
            name = f".sigil.effect.request.{len(self.module.globals)}"
            retain = self._emit_effect_frame_callback(request_type, fields, f"{name}.retain", retain=True)
            release = self._emit_effect_frame_callback(request_type, fields, f"{name}.release", retain=False)
        allocator = self.module.globals.get("sigil_effect_frame_new") or ir.Function(
            self.module,
            ir.FunctionType(pointer, (pointer, ir.IntType(64), action_type, action_type)),
            name="sigil_effect_frame_new",
        )
        size = self._builder.ptrtoint(
            self._builder.gep(ir.Constant(request_type.as_pointer(), None), (ir.Constant(ir.IntType(32), 1),)),
            ir.IntType(64),
        )
        return self._builder.call(
            allocator,
            (
                self._builder.bitcast(source, pointer),
                size,
                retain,
                release,
            ),
        )
