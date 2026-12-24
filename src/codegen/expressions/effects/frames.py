"""Emission of cloned effect continuations."""

from llvmlite import ir

from src.analyzer.types import COMPLEX
from src.codegen.expressions.effects.frame_types import EffectFrameType
from src.codegen.expressions.effects.worklist import RELEASE, SHARE


class EffectFrameCodegenMixin:
    def _effect_frame_type(self, fields) -> ir.Type:
        """Name a frame layout, because LLVM text repeats a literal struct at every field access."""
        names = self.__dict__.setdefault("_effect_frame_types", {})
        key = tuple(fields)
        frame = names.get(key)
        if frame is None:
            frame = names[key] = self.module.context.get_identified_type(f"sigil.frame.{len(names)}")
            frame.set_body(*key)
        return frame

    def _effect_outcome_type(self, return_type):
        return ir.LiteralStructType(
            (ir.IntType(8), self._result_payload_llvm_type(return_type), ir.IntType(8).as_pointer())
        )

    def _emit_effect_frame_callback(self, frame_type, fields, name: str, *, retain: bool):
        pointer = ir.IntType(8).as_pointer()
        function = ir.Function(self.module, ir.FunctionType(ir.VoidType(), (pointer,)), name=name)
        function.linkage = "private"
        previous_builder = self._builder
        self._builder = ir.IRBuilder(function.append_basic_block("entry"))
        try:
            payload = self._builder.bitcast(function.args[0], frame_type.as_pointer())
            for index, (_, semantic_type) in enumerate(fields):
                slot = self._builder.gep(
                    payload, [ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), index)], inbounds=True
                )
                value = self._builder.load(slot)
                if isinstance(semantic_type, EffectFrameType):
                    self._emit_cps_frame_actions([(value, slot, SHARE if retain else RELEASE)])  # type: ignore[attr-defined]
                    continue
                if self._type_ops_contains_complex(semantic_type):
                    if retain:
                        if semantic_type == COMPLEX:
                            present = self._builder.function.append_basic_block("complex_frame_copy")
                            done = self._builder.function.append_basic_block("complex_frame_copy_done")
                            self._builder.cbranch(
                                self._builder.icmp_unsigned("!=", value, ir.Constant(value.type, None)), present, done
                            )
                            self._builder.position_at_end(present)
                            self._builder.store(self._acquire_value(value, semantic_type), slot)
                            self._builder.branch(done)
                            self._builder.position_at_end(done)
                        else:
                            self._builder.store(self._acquire_value(value, semantic_type), slot)
                    else:
                        self._release_typeops_value(value, semantic_type)
                elif retain:
                    self._retain_managed(value, semantic_type)
                else:
                    self._release_managed(value, semantic_type)
            self._builder.ret_void()
        finally:
            self._builder = previous_builder
        return function

    def _emit_effect_heap_frame(self, frame: dict):
        if not frame:
            return None
        fields = tuple(frame.values())
        frame_type = self._effect_frame_type(value.type for value, _ in fields)
        source = self._entry_alloca(frame_type, "effect.frame.source")
        for index, (value, _) in enumerate(fields):
            slot = self._builder.gep(
                source, [ir.Constant(ir.IntType(32), 0), ir.Constant(ir.IntType(32), index)], inbounds=True
            )
            self._builder.store(value, slot)
        pointer = ir.IntType(8).as_pointer()
        callback_type = ir.FunctionType(ir.VoidType(), (pointer,)).as_pointer()
        retain = release = ir.Constant(callback_type, None)
        if any(
            self._managed_runtime(semantic_type, "retain") is not None
            or self._managed_value_needs_traversal(semantic_type)
            or self._type_ops_contains_complex(semantic_type)
            for _, semantic_type in fields
        ):
            name = f".sigil.effect.frame.{len(self.module.globals)}"
            retain = self._emit_effect_frame_callback(frame_type, fields, f"{name}.retain", retain=True)
            release = self._emit_effect_frame_callback(frame_type, fields, f"{name}.release", retain=False)
        runtime = self.module.globals.get("sigil_effect_frame_new") or ir.Function(
            self.module,
            ir.FunctionType(pointer, (pointer, ir.IntType(64), callback_type, callback_type)),
            name="sigil_effect_frame_new",
        )
        size = self._builder.ptrtoint(
            self._builder.gep(ir.Constant(frame_type.as_pointer(), None), [ir.Constant(ir.IntType(32), 1)]),
            ir.IntType(64),
        )
        payload = self._builder.call(runtime, (self._builder.bitcast(source, pointer), size, retain, release))
        return payload, frame_type

    def _release_effect_heap_frame(self, heap_frame) -> None:
        if heap_frame is None:
            return
        pointer = ir.IntType(8).as_pointer()
        runtime = self.module.globals.get("sigil_effect_frame_release") or ir.Function(
            self.module, ir.FunctionType(ir.VoidType(), (pointer,)), name="sigil_effect_frame_release"
        )
        self._builder.call(runtime, (heap_frame[0],))
