"""Resolve effectful callable signatures for runtime handlers."""

from llvmlite import ir

from src.analyzer.types import FunctionType
from src.parser.schema import ASTNode, ASTType


class HandlerSignatureCPSCodegenMixin:
    def _cps_shared_capture_names(self):
        shared = getattr(self, "_cps_shared_handler", None)
        if shared is None:
            return set()
        return {name for name, (_, slot) in shared[1].items() if self._locals.get(name) is slot}

    def _cps_alias_shared_captures(self, aliases):
        """Give each target name the environment field recorded for its source name."""
        shared = getattr(self, "_cps_shared_handler", None)
        if shared is None:
            return
        layout, fields = shared
        moved = {target: fields[source] for source, target in aliases.items() if source in fields}
        if moved:
            self._cps_shared_handler = (layout, {**fields, **moved})

    def _cps_rebind_shared_captures(self, environment, names):
        shared = getattr(self, "_cps_shared_handler", None)
        if shared is None or environment is None or not names:
            return
        layout, original = shared
        slots = dict(original)
        parent = self._builder.bitcast(environment, layout.as_pointer())
        zero = ir.Constant(ir.IntType(32), 0)
        for name in names:
            index = original[name][0]
            slot = self._builder.gep(parent, (zero, ir.Constant(ir.IntType(32), index)))
            self._locals[name] = slot
            slots[name] = (index, slot)
        self._cps_shared_handler = (layout, slots)

    def _cps_referenced_locals(self, statements):
        pending = list(self._nodes(statements))
        visited = set()
        while pending:
            child = pending.pop()
            if id(child) in visited:
                continue
            visited.add(id(child))
            if child.type in {ASTType.IDENTIFIER, ASTType.CLASS_MEMBER_ACCESS, ASTType.CALL_EXPRESSION}:
                yield str(child.value)
            if isinstance(child.value, (ASTNode, list, tuple)):
                pending.extend(self._nodes(child.value))

    def _cps_outer_handler_captures(self, node):
        referenced = set()
        for clause in node.children[1:]:
            shadowed = set(clause.value[2])
            for statement in clause.children:
                referenced.update(
                    name
                    for name in self._cps_referenced_locals([statement])
                    if name in self._locals and name not in shadowed
                )
                if statement.type in {ASTType.VARIABLE_DECLARATION, ASTType.CONSTANT_DECLARATION}:
                    shadowed.add(statement.value.name)
        return [
            (name, slot, self._local_semantic_types[name])
            for name, slot in self._locals.items()
            if name in referenced and name in self._local_semantic_types
        ]

    def _cps_handler_environment(self, captures):
        if not captures:
            return None, None
        integer = ir.IntType(32)
        pointer = ir.IntType(8).as_pointer()
        layout = ir.LiteralStructType(tuple(slot.type.pointee for _, slot, _ in captures))
        storage = self._entry_alloca(layout, "handler.captures")
        for index, (_, slot, _) in enumerate(captures):
            field = self._builder.gep(storage, (ir.Constant(integer, 0), ir.Constant(integer, index)))
            self._builder.store(self._builder.load(slot), field)
        action_type = ir.FunctionType(ir.VoidType(), (pointer,))
        callbacks = []
        saved_builder = self._builder
        for action in ("retain", "release"):
            callback = ir.Function(
                self.module, action_type, name=f".sigil.effect.captures.{action}.{len(self.module.globals)}"
            )
            callback.linkage = "private"
            self._builder = ir.IRBuilder(callback.append_basic_block("entry"))
            environment = self._builder.bitcast(callback.args[0], layout.as_pointer())
            for index, (_, _, kind) in enumerate(captures):
                field = self._builder.gep(environment, (ir.Constant(integer, 0), ir.Constant(integer, index)))
                value = self._builder.load(field)
                if self._cps_owned_value_type(kind):
                    if action == "retain":
                        self._retain_managed(value, kind)
                    else:
                        self._release_managed(value, kind)
            self._builder.ret_void()
            callbacks.append(callback)
        self._builder = saved_builder
        allocate = self.module.globals.get("sigil_effect_frame_new") or ir.Function(
            self.module,
            ir.FunctionType(pointer, (pointer, ir.IntType(64), action_type.as_pointer(), action_type.as_pointer())),
            name="sigil_effect_frame_new",
        )
        size = self._builder.ptrtoint(
            self._builder.gep(ir.Constant(layout.as_pointer(), None), (ir.Constant(integer, 1),)), ir.IntType(64)
        )
        return self._builder.call(allocate, (self._builder.bitcast(storage, pointer), size, *callbacks)), layout

    def _cps_restore_handler_captures(self, runner, layout, captures):
        if not captures:
            return
        integer = ir.IntType(32)
        environment = self._builder.bitcast(runner.args[1], layout.as_pointer())
        for index, (name, _, semantic_type) in enumerate(captures):
            field = self._builder.gep(environment, (ir.Constant(integer, 0), ir.Constant(integer, index)))
            self._locals[name] = field
            self._local_semantic_types[name] = semantic_type

    def _cps_release_handler_environment(self, environment, layout, captures):
        if not captures:
            return
        integer = ir.IntType(32)
        fields = self._builder.bitcast(environment, layout.as_pointer())
        for index, (_, slot, kind) in enumerate(captures):
            field = self._builder.gep(fields, (ir.Constant(integer, 0), ir.Constant(integer, index)))
            value = self._builder.load(field)
            if self._cps_owned_value_type(kind):
                self._retain_managed(value, kind)
                self._release_managed(self._builder.load(slot), kind)
            self._builder.store(value, slot)
        pointer = ir.IntType(8).as_pointer()
        release = self.module.globals.get("sigil_effect_frame_release") or ir.Function(
            self.module, ir.FunctionType(ir.VoidType(), (pointer,)), name="sigil_effect_frame_release"
        )
        self._builder.call(release, (environment,))

    def _cps_handler_boundary(self, runner):
        boundary = ir.Function(self.module, runner.function_type, name=f"{runner.name}.boundary")
        boundary.linkage = "private"
        saved_builder = self._builder
        try:
            self._builder = ir.IRBuilder(boundary.append_basic_block("entry"))
            routed = self._builder.call(runner, tuple(boundary.args))
            tag = self._builder.extract_value(routed, 0)
            aborted = self._builder.icmp_unsigned("==", tag, ir.Constant(ir.IntType(8), 2))
            normal = self._builder.select(aborted, ir.Constant(ir.IntType(8), 0), tag)
            self._builder.ret(self._builder.insert_value(routed, normal, 0))
        finally:
            self._builder = saved_builder
        return boundary

    def _runtime_cps_signature(self, computation):
        if computation.type in {ASTType.CLASS_MEMBER_ACCESS, ASTType.CALL_EXPRESSION}:
            method = self._runtime_cps_method_signature(computation)
            if method is not None:
                return method
        symbol = computation.metadata.get("resolved_symbol")
        signature = computation.metadata.get("specialized_signature") or getattr(symbol, "type", None)
        if isinstance(signature, FunctionType) and self._type_substitutions:
            signature = self._substitute_type(signature, self._type_substitutions)
        if (
            not isinstance(signature, FunctionType)
            or not signature.effects - {"Blocking"}
            or any(
                not self._handle_computation_is_pure(argument)
                and not (argument.type == ASTType.RECORD_LITERAL and self._cps_pure_record_literal(argument))
                for argument in computation.children
            )
        ):
            return None
        omitted = computation.metadata.get("bound_argument_defaults")
        if (
            omitted is None
            and any(signature.default_effects)
            or omitted is not None
            and any(used and effects for used, effects in zip(omitted, signature.default_effects, strict=False))
        ):
            return None
        callable_types = [self._callable_function_type(signature)]
        callable_types.extend(
            self._callable_function_type(parameter)
            for parameter in signature.parameters
            if isinstance(parameter, FunctionType) and parameter.effects - {"Blocking"}
        )
        if any(
            function.linkage != "private"
            and function.name.startswith("lambda.")
            and any(function.function_type == callable_type for callable_type in callable_types)
            and function.blocks
            and "llvm.trap" in str(function.blocks[0])
            for function in self.module.functions
        ):
            return None
        return signature
