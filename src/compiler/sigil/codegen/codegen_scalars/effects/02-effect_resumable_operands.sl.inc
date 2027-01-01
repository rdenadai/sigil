    # Whether no construct here runs a suspending operation where no frame can
    # stop for it: a function value made inline, a nested handle or an await.
    fn resumable_admissible(self, node: Node, frames: ResumableFrames) -> bool:
        # Its body runs when the value is called, which the call decides.
        if node.kind == 'LambdaExpression':
            return true
        # The other lowerings write these for a `finally` that they run
        # themselves. A frame that is discarded would not run it.
        if node.kind in ['EffectCleanup', 'EffectBoundTry']:
            return false
        if self.resumable_enclosed(node, frames):
            return true
        if node.kind in ['HandleExpression', 'AwaitExpression']:
            return self.resumable_untouched(node, frames)
        for child in node.children:
            if not self.resumable_admissible(child, frames):
                return false
        return true

    # A nested handler that answers every suspending operation keeps the requests
    # of its subject to itself, as long as its clauses make none.
    fn resumable_enclosed(self, node: Node, frames: ResumableFrames) -> bool:
        if node.kind != 'HandleExpression':
            return false
        let handled: set[string] = {}
        for index in 1..node.children.len():
            let clause = node.children.get(index)
            if clause.kind != 'HandlerClause' or not self.resumable_untouched(clause, frames):
                return false
            handled.add(self.effect_key(clause.children.get(clause.children.len() - 2)))
        let unhandled: set[string] = {}
        for operation in frames.keys:
            if operation not in handled:
                unhandled.add(operation)
        return not self.may_request(node.children.get(0), unhandled, frames, {})

    # Whether running this node can perform one of these operations. A call that
    # cannot be followed counts as one that does.
    fn may_request(self, node: Node, operations: set[string], frames: ResumableFrames,
                   visited: set[string]) -> bool:
        if operations.len() == 0:
            return false
        if node.kind == 'PerformExpression':
            if self.effect_key(node.children.get(node.children.len() - 1)) in operations:
                return true
        if self.may_call_value(node, frames) or node.kind in ['IndexedCall', 'PipeExpression', 'ReceiverMember']:
            return true
        if node.kind == 'ClassMemberAccess' and node.children.len() != 0:
            let call = node.children.get(0)
            if call.kind != 'CallExpression' or self.resumable_method_reaches(call.value, frames):
                return true
        else if node.kind == 'CallExpression' and node.value not in visited:
            if self.local_or_global(node.value) is StorageSlot:
                return true
            let target = self.signatures.get(qualified(self.scope, node.value))
            if target is Signature and user_effects(target):
                if target.module_name != self.scope:
                    return true
                visited.add(node.value)
                for statement in target.body:
                    if self.may_request(statement, operations, frames, visited):
                        return true
        for child in node.children:
            if self.may_request(child, operations, frames, visited):
                return true
        return false

    fn handle_effect(self, node: Node, kind: string) -> Result[Operand, CodegenError]:
        let outer_names = self.clause_names
        let names: list[string] = []
        let seen: set[string] = {}
        for index in 1..node.children.len():
            self.read_locals(node.children.get(index), names, seen)
        self.clause_names := seen
        let result = self.handle_effect_clauses(node, kind)
        self.clause_names := outer_names
        return result

    fn handle_effect_clauses(self, node: Node, kind: string) -> Result[Operand, CodegenError]:
        # Nothing in an enclosed handle stops the surrounding frame.
        let frames = self.resumable
        if frames is ResumableFrames and self.resumable_enclosed(node, frames):
            self.resumable := None
            let result = self.handle_effect(node, kind)
            self.resumable := frames
            return result
        if not self.in_task_body or not self.spawns_task(node):
            return self.handle_effect_or_frames(node, kind)
        self.native_declarations.set('sigil_task_scope_open', 'declare ptr @sigil_task_scope_open()')
        let scope = self.output('call ptr @sigil_task_scope_open()')
        self.task_scopes.append(scope)
        let result = try self.handle_effect_or_frames(node, kind)
        let _ = self.task_scopes.pop()
        let status = self.close_task_scope(scope)
        let cancelled = self.output(`icmp ne i8 {status}, 0`)
        let label = self.next_label()
        self.lines.append(`    br i1 {cancelled}, label %scope_cancel{label}, label %scope_joined{label}`)
        self.lines.append(`scope_cancel{label}:`)
        self.release(result)
        try self.emit_control_exit(ControlExit { payload: Operand { kind: 'none', value: '0' }, task_cancelled: true })
        self.lines.append(`scope_joined{label}:`)
        return Ok(result)

    # The operands of an expression in evaluation order. Empty when the
    # expression does not evaluate them all unconditionally.
    fn strict_operands(self, node: Node) -> Result[list[Node], CodegenError]:
        let found: list[Node] = []
        if node.kind == 'PerformExpression':
            for index in 0..(node.children.len() - 1):
                found.append(node.children.get(index))
            return Ok(found)
        if node.kind == 'ClassMemberAccess' and node.children.len() == 1:
            return self.member_operands(node)
        if node.kind == 'MatchExpression' and node.children.len() != 0:
            found.append(node.children.get(0))
            return Ok(found)
        let strict = node.kind in ['BinaryExpression', 'UnaryExpression', 'ListLiteral', 'TupleLiteral', 'SetLiteral',
                                   'ArrayLiteral', 'IndexExpression', 'StringTemplate', 'CastExpression',
                                   'RangeExpression', 'CallExpression', 'IndexedCall', 'ReceiverMember',
                                   'RecordLiteral', 'MapLiteral', 'PipeExpression']
        if node.kind == 'LogicalExpression':
            strict := not short_circuit(node)
        if not strict:
            return Ok(found)
        if node.kind == 'PipeExpression':
            found.append(node.children.get(0))
            return Ok(found)
        let operands = node.children
        if node.kind == 'ReceiverMember' and node.children.len() == 2 and node.children.get(1).kind == 'CallExpression':
            operands := [node.children.get(0), ...node.children.get(1).children]
        for child in operands:
            if child.kind in ['RecordField', 'MapEntry']:
                for part in child.children:
                    found.append(part)
                continue
            if child.kind == 'NamedArgument':
                found.append(collection_argument(child))
                continue
            if child.kind != 'SpreadExpression':
                found.append(child)
                continue
            # A spread tuple cannot change, so its parts can be held. A spread
            # list could change while the function is suspended.
            let source = child.children.get(0)
            if source.kind == 'TupleLiteral':
                for item in source.children:
                    found.append(item)
            else if fixed_tuple_kind(self.node_kind(source)):
                found.append(source)
            else if node.kind == 'ListLiteral' and self.node_kind(source).starts_with('list['):
                # The literal copies a list where it is written, before a later
                # request can change it.
                found.append(Node('EffectListSnapshot', child.value, child.token, [source]))
            else:
                found.append(child)
        return Ok(found)

    fn member_operands(self, node: Node) -> Result[list[Node], CodegenError]:
        let call = node.children.get(0)
        loop call.kind == 'ClassMemberAccess' and call.children.len() == 1:
            call := call.children.get(0)
        let found: list[Node] = []
        if call.kind != 'CallExpression':
            return Ok(found)
        let direct = node.children.get(0).kind == 'CallExpression'
        let frames = self.resumable
        if frames is not ResumableFrames:
            return Ok(found)
        let requests = false
        for argument in call.children:
            if argument.kind == 'SpreadExpression':
                return Err(unsupported(argument))
            if self.resumable_performs(argument, frames, {}):
                requests := true
        if not requests:
            return Ok(found)
        # A handler can replace a field, which is read before the arguments.
        if not direct:
            return Err(unsupported(node))
        # A global receiver is read before the arguments.
        if self.resumable_global(node.value) and self.values.get(node.value) is None:
            if self.receiver_slot(node) is not StorageSlot:
                return Err(unsupported(node))
            found.append(Node('EffectGlobalReceiver', node.value, node.token, [node]))
        for argument in call.children:
            if argument.kind != 'TypeArguments':
                found.append(argument.kind == 'NamedArgument' ? collection_argument(argument) : argument)
        return Ok(found)

    # A value that reads the same after a suspension as before it.
    fn resumable_stable(self, node: Node) -> bool:
        if self.resumable_constant(node) or node.kind in ['StringLiteral', 'NoneLiteral', 'LambdaExpression']:
            return true
        if node.kind in ['ListLiteral', 'MapLiteral'] and node.children.len() == 0:
            return true
        if node.kind == 'Identifier':
            return self.values.contains(node.value)
        return false

    fn bound_operands(self, node: Node, frames: ResumableFrames) -> Result[list[Node], CodegenError]:
        let bound: list[Node] = []
        if not self.resumable_performs(node, frames, {}):
            return Ok(bound)
        let operands = try self.strict_operands(node)
        let last: int64 = -1
        for index in 0..operands.len():
            if self.resumable_performs(operands.get(index), frames, {}):
                last := index
        # A match keeps its subject while an arm is suspended.
        if node.kind == 'MatchExpression' and last < 0 and operands.len() == 1:
            last := 0
        if last < 0:
            return Ok(bound)
        # A global function value is read before the arguments of its call.
        if node.kind == 'CallExpression' and self.values.get(node.value) is None and self.resumable_global(node.value):
            return Err(unsupported(node))
        # A nested handler among the operands can write a local.
        let writes = false
        for index in 0..(last + 1):
            writes := writes or contains_handle(operands.get(index))
        for index in 0..(last + 1):
            let operand = operands.get(index)
            if self.resumable_stable(operand) and not (writes and operand.kind == 'Identifier') or self.held_operand(operand) is HeldOperand:
                continue
            # A template formats each part before it evaluates the next one.
            if node.kind == 'StringTemplate' and not self.resumable_fixed_text(operand, frames):
                return Err(unsupported(node))
            bound.append(operand)
        return Ok(bound)

    fn bound_expression(self, node: Node, operands: list[Node]) -> Result[Operand, CodegenError]:
        let start = self.resumable_held.len()
        let slots: list[string] = []
        for item in operands:
            let operand = try self.held_value(item)
            let slot = ''
            if operand.kind != 'none' and self.needs_storage(operand.kind):
                let value = operand.owned ? operand.value : self.retain(operand)
                slot := self.hold_temporary(Operand { ...operand, value: value, owned: true })
                slots.append(slot)
            else if operand.kind != 'none':
                let ty = self.layouts.llvm_type(operand.kind)
                slot := self.entry_slot(ty)
                self.lines.append(`    store {ty} {operand.value}, ptr {slot}`)
            let read = item.kind == 'EffectListSnapshot' ? item.children.get(0) : item
            self.resumable_held.append(HeldOperand(read, slot, operand))
        let result = try self.expression(node)
        # The result can borrow from a held operand, which is released below.
        if slots.len() != 0 and result.kind != 'none' and self.needs_storage(result.kind) and not result.owned:
            result := Operand { ...result, value: self.retain(result), owned: true }
        loop self.resumable_held.len() > start:
            let held = self.resumable_held.remove(self.resumable_held.len() - 1)
            # An operand that the lowering did not read here would run twice.
            if not held.used:
                return Err(unsupported(node))
        for slot in slots:
            for index in 0..self.managed_slots.len():
                let kept = self.managed_slots.get(index)
                if kept.address == slot:
                    let ty = self.layouts.llvm_type(kept.kind)
                    let value = self.output(`load {ty}, ptr {slot}`)
                    self.release(Operand { kind: kept.kind, value: value, owned: true })
                    let _ = self.managed_slots.remove(index)
                    break
        return Ok(result)

    # Whether some value must survive a request in this computation: an operand
    # before a request, a compound write of its answer, or a second request.
    fn handle_keeps_operands(self, node: Node, kind: string) -> bool:
        let computation = self.handled_computation(node.children.get(0), kind)
        if computation is not IndirectComputation:
            return false
        let frames = ResumableFrames()
        for index in 1..node.children.len():
            let clause = node.children.get(index)
            if single_shot_clause(clause, result_clause=kind.starts_with('Result[')) is None:
                let reference = clause.children.get(clause.children.len() - 2)
                let names = reference.value.split('.')
                frames.keys.append(self.effect_key(reference))
                frames.effects.add(names.get(names.len() - 1))
        let visited: set[string] = {computation.routine.name}
        # The operands of a method call are only listed inside a frame.
        let previous = self.resumable
        self.resumable := frames
        let repeated = self.repeated_requests(computation.routine.body, frames, {computation.routine.name})
        # A frame nests one native call for each resumption, so a computation
        # that repeats requests takes frames only for what the shapes get wrong.
        let found = false
        if repeated < 2:
            for statement in computation.routine.body:
                found := found or self.keeps_operands(statement, frames, visited, repeated == 1)
        self.resumable := previous
        return found

    # 2 when a loop makes requests, 1 when a recursive call does, else 0.
    fn repeated_requests(self, nodes: list[Node], frames: ResumableFrames, path: set[string]) -> int64:
        let found: int64 = 0
        for node in nodes:
            if node.kind == 'LoopStatement' and self.resumable_performs(node, frames, {}):
                return 2
            if node.kind == 'ForStatement' and self.resumable_performs(node.children.get(2), frames, {}):
                return 2
            if node.kind == 'CallExpression':
                let target = self.signatures.get(qualified(self.scope, node.value))
                if target is Signature and self.resumable_reaches(target, frames):
                    if node.value in path:
                        found := found > 1 ? found : 1
                    else:
                        path.add(node.value)
                        let inner = self.repeated_requests(target.body, frames, path)
                        let _ = path.remove(node.value)
                        found := found > inner ? found : inner
            let below = self.repeated_requests(node.children, frames, path)
            found := found > below ? found : below
        return found

    # Whether an operand that requests comes after another value of its expression.
    fn operand_follows_value(self, node: Node, frames: ResumableFrames, strict: bool) -> bool:
        # The shapes hold one side of integer arithmetic.
        if (strict and node.kind == 'BinaryExpression' and node.token.kind in ['+', '-', '*'] and
            signed(self.node_kind(node)) and not (self.resumable_performs(node.children.get(0), frames, {}) and
            self.resumable_performs(node.children.get(1), frames, {}))):
            return false
        if node.kind == 'ChainedComparisonExpression':
            return self.follows_value(node.children, frames)
        return match self.strict_operands(node):
            Ok(items) => self.follows_value(items, frames)
            Err(_) => true

    fn follows_value(self, items: list[Node], frames: ResumableFrames) -> bool:
        let earlier = false
        for item in items:
            if self.resumable_performs(item, frames, {}):
                if earlier:
                    return true
                earlier := true
            else if not self.resumable_constant(item) and item.kind != 'StringLiteral':
                earlier := true
        return false

    fn keeps_operands(self, node: Node, frames: ResumableFrames, visited: set[string], strict: bool) -> bool:
        if node.kind == 'AssignmentExpression' and node.token.kind != ':=' and node.children.len() == 2:
            if self.resumable_performs(node.children.get(1), frames, {}):
                return true
        if self.operand_follows_value(node, frames, strict):
            return true
        if node.kind == 'CallExpression' and node.value not in visited:
            let target = self.signatures.get(qualified(self.scope, node.value))
            if target is Signature and user_effects(target):
                visited.add(node.value)
                for statement in target.body:
                    if self.keeps_operands(statement, frames, visited, strict):
                        return true
        if node.kind == 'ClassMemberAccess' and node.children.len() != 0:
            let call = node.children.get(0)
            if call.kind == 'CallExpression' and `.{call.value}` not in visited:
                visited.add(`.{call.value}`)
                for unit in self.layouts.modules.values():
                    for layout in unit.analysis.records.class_layouts.values():
                        let method = layout.methods.get(call.value)
                        if method is ClassMethod and self.resumable_reaches(method.signature, frames):
                            for statement in method.signature.body:
                                if self.keeps_operands(statement, frames, visited, strict):
                                    return true
        for child in node.children:
            if self.keeps_operands(child, frames, visited, strict):
                return true
        return false

    fn resumable_global(self, name: string) -> bool:
        return self.global_slots.contains(qualified(self.scope, name))

    fn held_operand(self, node: Node) -> Option[HeldOperand]:
        for held in self.resumable_held:
            if held.node.kind == node.kind and held.node.token == node.token and held.node.value == node.value:
                return held
        return None

    fn held_value(self, item: Node) -> Result[Operand, CodegenError]:
        if item.kind != 'EffectGlobalReceiver':
            return self.expression(item)
        let access = item.children.get(0)
        let stored = self.receiver_slot(access)
        if stored is not StorageSlot:
            return Err(unsupported(access))
        let info = self.kinds.get(key(access.kind, access.token, access.value))
        let kind = info is Annotation and info.reference_module == '@narrowed' ? self.resolve_kind(info.variant) : stored.kind
        return Ok(self.read_expression_slot(stored, kind))

    # Constants that are written where they are used. Every other operand is a
    # value of the step function, which a suspension loses.
    fn resumable_constant(self, node: Node) -> bool:
        return node.kind in ['IntegerLiteral', 'FloatLiteral', 'BooleanLiteral', 'CharLiteral', 'ByteLiteral',
                             'TemplateText', 'TypeArguments', 'TypeAnnotation']

    fn resumable_fixed_text(self, node: Node, frames: ResumableFrames) -> bool:
        if node.kind == 'TemplateText' or self.held_operand(node) is HeldOperand:
            return true
        if self.resumable_performs(node, frames, {}):
            return true
        let kind = self.node_kind(node)
        return signed(kind) or kind in ['string', 'bool']

    fn resumable_method_reaches(self, name: string, frames: ResumableFrames) -> bool:
        for unit in self.layouts.modules.values():
            for layout in unit.analysis.records.class_layouts.values():
                let method = layout.methods.get(name)
                if method is ClassMethod and self.resumable_reaches(method.signature, frames):
                    return true
        return false

    # Whether a nested handle or await stays clear of the suspending effects,
    # so that no frame stops while it runs.
    fn resumable_untouched(self, node: Node, frames: ResumableFrames) -> bool:
        if node.kind == 'PerformExpression':
            if self.effect_key(node.children.get(node.children.len() - 1)) in frames.keys:
                return false
        if self.may_call_value(node, frames):
            return false
        if node.kind == 'CallExpression':
            let target = self.signatures.get(qualified(self.scope, node.value))
            if target is Signature and self.resumable_reaches(target, frames):
                return false
        if node.kind == 'ClassMemberAccess' and node.children.len() != 0:
            let call = node.children.get(0)
            if call.kind == 'CallExpression' and self.resumable_method_reaches(call.value, frames):
                return false
        for child in node.children:
            if not self.resumable_untouched(child, frames):
                return false
        return true

    fn read_held(self, held: HeldOperand) -> Operand:
        held.used := true
        if held.operand.kind == 'none':
            return held.operand
        let value = self.output(`load {self.layouts.llvm_type(held.operand.kind)}, ptr {held.slot}`)
        return Operand { ...held.operand, value: value, owned: false }
