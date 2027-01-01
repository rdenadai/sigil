    fn emit_checked_suspension(self, node: Node, clause: Node, kind: string, suspension: EffectSuspension,
                               fallback_slot: int64, optional_call: bool,
                               condition: Option[Node]) -> Result[Operand, CodegenError]:
        let reference = clause.children.get(clause.children.len() - 2)
        let names = reference.value.split('.')
        if self.suspension_calls_perform(suspension, self.effect_key(reference), names.get(names.len() - 1)):
            return Err(unsupported(clause))
        return self.emit_suspension(node, clause, kind, suspension, fallback_slot=fallback_slot,
                                    optional_call=optional_call, condition=condition)

    # A shape lowering reinstalls the handler only for the performs that it sees
    # in its statements. A call there that performs the same operation would find
    # no handler, so leave such a computation to the frames.
    fn suspension_calls_perform(self, suspension: EffectSuspension, operation: string, declared: string) -> bool:
        if suspension.accumulator is RecursiveAccumulator or suspension.capture_tail_call:
            return false
        let frames = ResumableFrames()
        frames.keys.append(operation)
        frames.effects.add(declared)
        self.collect_frame_targets(frames)
        return (self.calls_perform(suspension.bindings, frames) or
                self.calls_perform(suspension.remainder, frames))

    fn calls_perform(self, nodes: list[Node], frames: ResumableFrames) -> bool:
        for node in nodes:
            if self.may_call_value(node, frames):
                return true
            if node.kind == 'ClassMemberAccess' and node.children.len() != 0:
                let call = node.children.get(0)
                if call.kind == 'CallExpression' and self.resumable_method_reaches(call.value, frames):
                    return true
            if node.kind == 'CallExpression':
                let target = self.signatures.get(qualified(self.scope, node.value))
                if target is Signature and user_effects(target):
                    let visited: set[string] = {node.value}
                    for statement in target.body:
                        if self.resumable_performs(statement, frames, visited):
                            return true
            if self.calls_perform(node.children, frames):
                return true
        return false
