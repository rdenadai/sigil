    # A call through a function value inside a frame. A named function of this
    # module runs as a child frame. Every other way to make a value that can
    # suspend blocks the dispatch, so any other target is called directly.
    fn collect_frame_targets(self, frames: ResumableFrames) -> None:
        let others: set[string] = {}
        for unit in self.layouts.modules.values():
            for layout in unit.analysis.records.class_layouts.values():
                for name in layout.methods.keys():
                    others.add(name)
            for node in unit.nodes:
                self.collect_callable_names(node, frames, others, false)
        for unit in self.layouts.modules.values():
            # The annotation that codegen reads for a node names what it refers to.
            let written: map[string, Annotation] = {}
            for info in unit.analysis.annotations:
                let id = key(info.kind, info.token, info.value)
                if info.reference_module != '' or written.get(id) is None:
                    written.set(id, info)
            # A method call reads a value. Its creation is checked where it is made.
            let calls: set[string] = {}
            for node in unit.nodes:
                self.collect_member_calls(node, calls)
            for info in written.values():
                if key(info.kind, info.token, info.value) in calls:
                    continue
                if info.kind in ['Identifier', 'ClassMemberAccess', 'ReceiverMember', 'DecoratorValue']:
                    self.collect_frame_target(info, frames, others)
        for name in frames.callables:
            if self.signatures.contains(qualified(self.scope, name)):
                frames.blocked := true

    fn collect_member_calls(self, node: Node, calls: set[string]) -> None:
        if (node.kind == 'ClassMemberAccess' and node.children.len() != 0 and
            node.children.get(node.children.len() - 1).kind == 'CallExpression'):
            calls.add(key(node.kind, node.token, node.value))
        for child in node.children:
            self.collect_member_calls(child, calls)

    # Whether a local function names itself, which its frame routine cannot resolve.
    fn names_itself(self, body: list[Node], name: string) -> bool:
        for node in body:
            if node.value == name or self.names_itself(node.children, name):
                return true
        return false

    fn collect_frame_target(self, info: Annotation, frames: ResumableFrames, others: set[string]) -> None:
        if not self.suspending_kind(info.inferred, frames):
            return
        let found = self.signatures.get(qualified(info.reference_module, info.reference_name))
        if found is not Signature:
            # A method, a local function or a field. A variable only reads a value.
            if info.kind != 'Identifier' or info.value in others or info.value not in frames.callables:
                frames.blocked := true
            return
        for known in frames.targets:
            if known.module_name == found.module_name and known.name == found.name:
                return
        if (info.kind == 'DecoratorValue' or found.module_name != self.scope or found.generics.names.len() != 0 or
            found.asynchronous or found.c_import_name != '' or found.generator_element != '' or
            found.measure_group != '' or self.has_precondition(found)):
            frames.blocked := true
            return
        frames.targets.append(found)

    fn suspending_kind(self, kind: string, frames: ResumableFrames) -> bool:
        for required in callable_effects(kind):
            let parts = required.split('.')
            if parts.get(parts.len() - 1) in frames.effects:
                return true
        return false

    # The names that may hold a value that suspends, and the names of local
    # functions. A decorator makes such a value without naming a function.
    fn collect_callable_names(self, node: Node, frames: ResumableFrames, others: set[string],
                              nested: bool) -> None:
        if node.kind == 'Decorator':
            frames.decorated := true
        if node.kind in ['FunctionDeclaration', 'ClassMethod']:
            let signature = self.signatures.get(qualified(self.scope, node.value))
            if signature is Signature:
                for index in 0..signature.parameters.len():
                    if self.suspending_kind(signature.parameter_types.get(index), frames):
                        frames.callables.add(signature.parameters.get(index).value)
        if node.kind == 'VariableDeclaration' and node.children.len() != 0:
            let initial = node.children.get(node.children.len() - 1)
            if self.suspending_kind(self.node_kind(initial), frames):
                frames.callables.add(node.value)
        if node.kind == 'ForStatement' and node.children.len() == 3:
            for binding in node.children.get(0).children:
                if binding.kind == 'IdentifierPattern':
                    frames.callables.add(binding.value)
        let declares = node.kind == 'FunctionDeclaration'
        if declares and nested:
            others.add(node.value)
            if self.suspending_kind(self.node_kind(node), frames):
                frames.closures.add(node.value)
        for child in node.children:
            self.collect_callable_names(child, frames, others, nested or declares)

    # Whether this call reads a value that may suspend.
    fn may_call_value(self, node: Node, frames: ResumableFrames) -> bool:
        if node.kind != 'CallExpression':
            return false
        let slot = self.local_or_global(node.value)
        if slot is StorageSlot and (self.method_values.contains(slot.address) or
                                    self.local_callables.contains(slot.address) and self.suspending_kind(slot.kind, frames)):
            return true
        if self.signatures.contains(qualified(self.scope, node.value)):
            return false
        return (node.value in frames.closures or
                (frames.targets.len() != 0 or frames.closures.len() != 0 or frames.blocked) and
                node.value in frames.callables)

    # `handle f()`, where f is a value: the computation is a function that only
    # returns the call, with the value and the arguments as its parameters.
    fn indirect_computation(self, subject: Node, kind: string) -> Option[IndirectComputation]:
        if subject.kind != 'CallExpression':
            return None
        let slot = self.local_or_global(subject.value)
        if slot is not StorageSlot or self.local_callables.contains(slot.address):
            return None
        if not callable_kind(slot.kind) or not has_callable_user_effects(slot.kind):
            return None
        let parameters = [Node('Parameter', subject.value, subject.token, [])]
        let kinds = [slot.kind]
        let arguments = [Node('EffectValueRead', subject.value, subject.token, [])]
        let parts = callable_parts(slot.kind)
        if parts.len() != subject.children.len() + 1:
            return None
        for index in 0..subject.children.len():
            let child = subject.children.get(index)
            if child.kind in ['IntegerLiteral', 'BooleanLiteral']:
                continue
            if child.kind != 'Identifier' or self.local_or_global(child.value) is not StorageSlot:
                return None
            if child.value != subject.value:
                parameters.append(Node('Parameter', child.value, child.token, []))
                kinds.append(parts.get(index))
                arguments.append(child)
        let name = `.indirect.{subject.token.line}.{subject.token.column}`
        let body = [kind == 'none' ? subject : Node('ReturnStatement', '', subject.token, [subject])]
        let routine = Signature(name, subject.token, parameters, kinds, kind, body, GenericParameters())
        routine.module_name := self.scope
        routine.effects := callable_effects(slot.kind)
        return IndirectComputation(routine, Node('CallExpression', name, subject.token, arguments))

    # The computation of a handle as one routine. A subject that is not a call
    # of a named routine becomes a routine that returns it, with the locals that
    # it reads as parameters, so its requests run inside a frame as well.
    fn handled_computation(self, subject: Node, kind: string) -> Option[IndirectComputation]:
        let indirect = self.indirect_computation(subject, kind)
        if indirect is IndirectComputation:
            return indirect
        let named = self.resumable_routine(subject, kind)
        if named is Signature:
            return IndirectComputation(named, subject)
        # A call of a local function value keeps its own lowering, and no such
        # value moves into the routine: its requests would not stop the frame.
        if subject.kind == 'CallExpression' and self.values.contains(subject.value):
            return None
        let names: list[string] = []
        self.read_locals(subject, names, {})
        let parameters: list[Node] = []
        let kinds: list[string] = []
        let arguments: list[Node] = []
        # The routine would keep a copy of a local that a clause can write.
        for name in names:
            if name in self.clause_names:
                return None
        for name in names:
            let slot = self.values.get(name)
            if (slot is not StorageSlot or self.local_callables.contains(slot.address) or
                callable_kind(slot.kind) and has_callable_user_effects(slot.kind)):
                return None
            parameters.append(Node('Parameter', name, subject.token, []))
            kinds.append(slot.kind)
            arguments.append(Node('EffectValueRead', name, subject.token, []))
        let name = `.subject.{subject.token.line}.{subject.token.column}`
        let body = [kind == 'none' ? subject : Node('ReturnStatement', '', subject.token, [subject])]
        let routine = Signature(name, subject.token, parameters, kinds, kind, body, GenericParameters())
        routine.module_name := self.scope
        return IndirectComputation(routine, Node('CallExpression', name, subject.token, arguments))

    fn read_locals(self, node: Node, names: list[string], seen: set[string]) -> None:
        if (node.kind in ['Identifier', 'CallExpression', 'ClassMemberAccess', 'IndexedCall'] and
            self.values.contains(node.value) and node.value not in seen):
            seen.add(node.value)
            names.append(node.value)
        for child in node.children:
            self.read_locals(child, names, seen)

    # A call of a local function runs as a child frame: a routine that takes
    # what the function captured as more parameters.
    fn frame_closure_call(self, node: Node, slot: StorageSlot, closure_kind: string) -> Result[Option[Operand], CodegenError]:
        let frames = self.resumable
        let declared = self.local_callables.get(slot.address)
        if frames is not ResumableFrames or declared is not LocalCallable or not self.frames_closure(node, declared):
            return Ok(None)
        return self.run_closure_frame(node, slot, closure_kind, declared)

    # Whether this call of a local function can run as a child frame.
    fn frames_closure(self, node: Node, declared: LocalCallable) -> bool:
        let written = declared.signature
        if (not self.closure_captures.contains(declared.label) or self.substitutions.len() != 0 or
            written.asynchronous or written.generator_element != '' or self.has_precondition(written) or
            node.children.len() != written.parameters.len()):
            return false
        for child in node.children:
            if child.kind in ['NamedArgument', 'SpreadExpression']:
                return false
        return true

    fn run_closure_frame(self, node: Node, slot: StorageSlot, closure_kind: string,
                         declared: LocalCallable) -> Result[Option[Operand], CodegenError]:
        let frames = self.resumable
        let captures = self.closure_captures.get(declared.label)
        let written = declared.signature
        if frames is not ResumableFrames or captures is not LocalCaptures:
            return Err(unsupported(node))
        let start = self.managed_slots.len()
        let closure = self.hold_argument(self.load_slot(slot, closure_kind))
        let environment = self.output(`extractvalue {CALLABLE_VALUE} {closure.value}, 1`)
        let parameters = [...written.parameters]
        let kinds = written.parameter_types.clone()
        let arguments: list[Node] = [...node.children]
        for index in 0..captures.names.len():
            let kind = captures.slots.get(index).kind
            let address = self.output(`getelementptr inbounds {captures.shape}, ptr {environment}, i32 0, i32 {index}`)
            let alias = `@capture{self.next_label()}`
            self.values.set(alias, StorageSlot { kind: kind, address: address })
            let inner = self.closure_inner.get(declared.label, {}).get(captures.names.get(index))
            if inner is BoundCallable:
                self.install_bound(address, inner)
            parameters.append(Node('Parameter', captures.names.get(index), node.token, []))
            kinds.append(kind)
            arguments.append(Node('EffectValueRead', alias, node.token, []))
        # A function that calls itself takes its own value as well.
        if self.names_itself(written.body, written.name):
            let alias = `@self{self.next_label()}`
            if self.local_callables.contains(slot.address):
                self.values.set(alias, slot)
            else:
                # The value was picked at run time: keep it where it is known.
                let own = self.entry_slot(CALLABLE_VALUE)
                self.lines.append(`    store {CALLABLE_VALUE} {closure.value}, ptr {own}`)
                self.local_callables.set(own, declared)
                self.values.set(alias, StorageSlot { kind: closure_kind, address: own })
            parameters.append(Node('Parameter', written.name, node.token, []))
            kinds.append(closure_kind)
            arguments.append(Node('EffectValueRead', alias, node.token, []))
        let name = `.closure{declared.label.slice(1, declared.label.len())}`
        let routine = Signature(name, written.token, parameters, kinds, written.return_type, written.body, written.generics)
        routine.module_name := self.scope
        routine.effects := callable_effects(closure_kind)
        let call = Node('CallExpression', name, node.token, arguments)
        for statement in routine.body:
            if not self.resumable_clause(statement, frames):
                return Err(unsupported(node))
        let result = try self.emit_resumable_call(call, routine)
        self.release_temporaries(start)
        return Ok(result)

    # The parameters of a routine that this call fills with a local function,
    # so the calls of them inside its frame are known.
    fn bound_callables(self, node: Node, routine: Signature) -> map[string, WrittenCallables]:
        let found: map[string, WrittenCallables] = {}
        if node.kind != 'CallExpression':
            return found
        for index in 0..node.children.len():
            let argument = node.children.get(index)
            if index >= routine.parameters.len() or argument.kind not in ['Identifier', 'EffectValueRead']:
                continue
            let slot = self.local_or_global(argument.value)
            if slot is not StorageSlot:
                continue
            let held = self.bound_value(slot.address)
            let name = routine.parameters.get(index).value
            if held is BoundCallable:
                found.set(name, WrittenCallables([held], [], []))
            else if callable_kind(slot.kind) and has_callable_user_effects(slot.kind):
                let written = WrittenCallables([], [], [])
                if (self.written_values(argument.value, slot.kind, written, {}) and
                    (written.closures.len() != 0 or written.methods.len() != 0)):
                    found.set(name, written)
        return found

    fn bound_value(self, address: string) -> Option[BoundCallable]:
        let declared = self.local_callables.get(address)
        if declared is not LocalCallable:
            return None
        let captures = self.closure_captures.get(declared.label)
        if captures is not LocalCaptures:
            return None
        return BoundCallable(declared, captures, self.closure_inner.get(declared.label, {}))

    fn install_bound(self, address: string, held: BoundCallable) -> None:
        self.local_callables.set(address, held.declared)
        self.closure_captures.set(held.declared.label, held.captures)
        self.closure_inner.set(held.declared.label, held.inner)

    fn record_closure(self, label: string, captures: LocalCaptures) -> None:
        self.closure_captures.set(label, captures)
        let inner: map[string, BoundCallable] = {}
        for index in 0..captures.names.len():
            let held = self.bound_value(captures.slots.get(index).address)
            if held is BoundCallable:
                inner.set(captures.names.get(index), held)
        self.closure_inner.set(label, inner)

    fn bound_suffix(self, bound: map[string, WrittenCallables]) -> string:
        let names = bound.keys()
        names.sort()
        let suffix = ''
        for name in names:
            let entry = bound.get(name)
            if entry is WrittenCallables:
                let written = `{name}=`
                for held in entry.closures:
                    written := `{written},{held.declared.label}`
                for candidate in entry.named:
                    written := `{written},{candidate.name}`
                for method in entry.methods:
                    written := `{written},{method.thunk}{method.target}`
                suffix := `{suffix}.{encoding.hex(encoding.utf8(written))}`
        return suffix

    fn install_bound_callables(self, label: string, frames: ResumableFrames) -> None:
        let bound = frames.bound.get(label, {})
        for name in bound.keys():
            let entry = bound.get(name)
            let slot = self.values.get(name)
            let body = self.source_body
            if entry is WrittenCallables and slot is StorageSlot and body is list[Node]:
                if (entry.closures.len() == 1 and entry.named.len() == 0 and entry.methods.len() == 0 and
                    not self.assigns(body, name)):
                    self.install_bound(slot.address, entry.closures.get(0))
                else:
                    self.written_callables.set(slot.address, entry)
                    for held in entry.closures:
                        self.closure_captures.set(held.declared.label, held.captures)
                        self.closure_inner.set(held.declared.label, held.inner)

    fn assigns(self, body: list[Node], name: string) -> bool:
        for node in body:
            # The target can also be a pattern that holds the name.
            if node.kind == 'AssignmentExpression' and node.children.len() != 0:
                if self.names_itself([node.children.get(0)], name):
                    return true
            if node.kind == 'DestructuringAssignment' and node.children.len() == 2:
                if self.names_itself([node.children.get(1)], name):
                    return true
            if self.assigns(node.children, name):
                return true
        return false

    # Like `names_itself`, without the text of a literal that spells the name.
    fn refers_to(self, body: list[Node], name: string) -> bool:
        for node in body:
            if node.value == name and not node.kind.ends_with('Literal') or self.refers_to(node.children, name):
                return true
        return false

    # The places that declare a name and the values that are written to it. False
    # when the name is used in a way that could bind it to something else.
    fn name_writes(self, body: list[Node], name: string, declared: list[Node], written: list[Node]) -> bool:
        for node in body:
            if node.kind == 'DestructuringAssignment' and node.children.len() == 2:
                let source = node.children.get(0)
                if not self.destructured_writes(source, node.children.get(1), name, written):
                    return false
                if not self.name_writes([source], name, declared, written):
                    return false
                continue
            if node.kind == 'DestructuringDeclaration' and self.names_itself([node], name):
                return false
            if node.kind == 'AssignmentExpression' and node.children.len() != 0:
                let target = node.children.get(0)
                if target.kind == 'Identifier' and target.value == name:
                    if node.children.len() != 2:
                        return false
                    written.append(node.children.get(1))
                else if target.kind != 'Identifier' and self.names_itself([target], name):
                    return false
            if node.value == name and not node.kind.ends_with('Literal'):
                if node.kind in ['VariableDeclaration', 'FunctionDeclaration']:
                    declared.append(node)
                else if node.kind not in ['Identifier', 'CallExpression']:
                    return false
            if not self.name_writes(node.children, name, declared, written):
                return false
        return true

    # `(f, g) := (a, b)` writes by position. Any other source is not known.
    fn destructured_writes(self, source: Node, pattern: Node, name: string, written: list[Node]) -> bool:
        if not self.names_itself([pattern], name):
            return true
        if (pattern.kind != 'TuplePattern' or source.kind != 'TupleLiteral' or
            pattern.children.len() != source.children.len()):
            return false
        for index in 0..pattern.children.len():
            let part = pattern.children.get(index)
            if part.kind == 'IdentifierPattern' and part.value == name:
                written.append(source.children.get(index))
            else if self.names_itself([part], name):
                return false
        return true

    # Every function that a written variable or parameter can hold, or false
    # when one of them is not known.
    fn written_values(self, name: string, kind: string, found: WrittenCallables, seen: set[string]) -> bool:
        if name in seen:
            return true
        seen.add(name)
        let body = self.source_body
        let slot = self.values.get(name)
        if body is not list[Node] or slot is not StorageSlot or slot.kind != kind:
            return false
        let declared: list[Node] = []
        let written: list[Node] = []
        if not self.name_writes(body, name, declared, written):
            return false
        let initial = self.written_callables.get(slot.address)
        if initial is WrittenCallables:
            if declared.len() != 0:
                return false
            for held in initial.closures:
                found.add_closure(held)
            for candidate in initial.named:
                found.named.append(candidate)
            for method in initial.methods:
                found.add_method(method)
        else:
            if declared.len() != 1:
                return false
            let declaration = declared.get(0)
            if declaration.kind != 'VariableDeclaration' or declaration.children.len() == 0:
                return false
            written.append(declaration.children.get(declaration.children.len() - 1))
        for value in written:
            if value.kind == 'ClassMemberAccess':
                if not self.written_method(value, kind, found):
                    return false
            else if value.kind != 'Identifier' or not self.written_value(value.value, kind, found, seen):
                return false
        return true

    fn written_value(self, name: string, kind: string, found: WrittenCallables, seen: set[string]) -> bool:
        let body = self.source_body
        if body is not list[Node]:
            return false
        let declared: list[Node] = []
        let written: list[Node] = []
        if not self.name_writes(body, name, declared, written) or declared.len() > 1:
            return false
        let slot = self.values.get(name)
        # A local function can be out of scope here, as one declared in a block.
        if declared.len() == 1 and declared.get(0).kind == 'FunctionDeclaration':
            let made = self.declared_closures.get(name)
            if made is not StorageSlot or slot is StorageSlot and slot.address != made.address:
                return false
            slot := made
        if slot is not StorageSlot:
            return declared.len() == 0 and written.len() == 0 and self.written_named(name, kind, found)
        if not self.local_callables.contains(slot.address):
            return self.written_values(name, kind, found, seen)
        let held = self.bound_value(slot.address)
        if held is not BoundCallable or slot.kind != kind or written.len() != 0:
            return false
        found.add_closure(held)
        return true

    # `object.method` written to a value: the thunk of the value and the method
    # that it holds tell this write from the others.
    fn written_method(self, value: Node, kind: string, found: WrittenCallables) -> bool:
        let body = self.source_body
        if (body is not list[Node] or value.children.len() != 1 or value.children.get(0).children.len() != 0 or
            value.children.get(0).kind not in ['Identifier', 'ClassMemberAccess'] or
            self.declarations(body, value.value) > 1):
            return false
        let receiver = self.values.get(value.value)
        if receiver is not StorageSlot:
            return false
        let layout = self.layouts.object_layout(receiver.kind)
        if layout is not LoweredClass:
            return false
        let member = value.children.get(0)
        let method = layout.method(member.value)
        if (method is not ClassMethod or method.signature.generics.names.len() != 0 or
            not user_effects(method.signature)):
            return false
        let target = self.method_dispatch_label(layout.source.name, method.signature, [], from_super=false)
        let shape = `\{ {self.layouts.payload_type(receiver.kind)}, ptr \}`
        let thunk = self.method_value_thunk(kind, receiver.kind, shape, '', member)
        let name = match thunk:
            Ok(label) => label
            Err(_) => ''
        if name == '':
            return false
        found.add_method(WrittenMethod(receiver.kind, member.value, `@{name}`, target))
        return true

    fn declarations(self, body: list[Node], name: string) -> int64:
        let count: int64 = 0
        for node in body:
            if node.value == name and node.kind in ['VariableDeclaration', 'FunctionDeclaration', 'IdentifierPattern']:
                count := count + 1
            count := count + self.declarations(node.children, name)
        return count

    fn written_named(self, name: string, kind: string, found: WrittenCallables) -> bool:
        let target = self.signatures.get(qualified(self.scope, name))
        let parts = callable_parts(kind)
        if (target is not Signature or target.module_name != self.scope or target.generics.names.len() != 0 or
            target.asynchronous or target.c_import_name != '' or target.generator_element != '' or
            target.measure_group != '' or self.has_precondition(target) or
            parts.len() != target.parameter_types.len() + 1 or parts.get(parts.len() - 1) != target.return_type):
            return false
        for index in 0..target.parameter_types.len():
            if parts.get(index) != target.parameter_types.get(index):
                return false
        for known in found.named:
            if known.name == target.name:
                return true
        found.named.append(target)
        return true

    # A call through a written variable or parameter that may hold a local
    # function. The function pointer picks which of the written values runs.
    fn frame_reassigned_call(self, node: Node, slot: StorageSlot, closure_kind: string) -> Result[Option[Operand], CodegenError]:
        let frames = self.resumable
        if (frames is not ResumableFrames or frames.direct or frames.decorated or node.kind != 'CallExpression' or
            self.local_callables.contains(slot.address) or junction_kind(self.node_kind(node))):
            return Ok(None)
        let lexical = self.values.get(node.value)
        if lexical is not StorageSlot or lexical.address != slot.address:
            return Ok(None)
        for child in node.children:
            if child.kind in ['NamedArgument', 'SpreadExpression']:
                return Ok(None)
        let found = WrittenCallables([], [], [])
        if (not self.written_values(node.value, closure_kind, found, {}) or
            found.closures.len() == 0 and found.methods.len() == 0):
            return Ok(None)
        for held in found.closures:
            if not self.frames_closure(node, held.declared):
                return Ok(None)
        let start = self.managed_slots.len()
        let closure = self.hold_argument(self.load_slot(slot, closure_kind))
        let target = self.output(`extractvalue {CALLABLE_VALUE} {closure.value}, 0`)
        let kind = self.node_kind(node)
        let answer = kind == 'none' ? '' : self.entry_slot(self.layouts.llvm_type(kind))
        let id = self.next_label()
        let done = `written_done{id}`
        for index in 0..found.closures.len():
            let declared = found.closures.get(index).declared
            let matched = self.output(`icmp eq ptr {target}, {declared.label}`)
            self.lines.append(`    br i1 {matched}, label %written_hit{id}_{index}, label %written_miss{id}_{index}`)
            self.lines.append(`written_hit{id}_{index}:`)
            let result = try self.run_closure_frame(node, slot, closure_kind, declared)
            if result is not Operand:
                return Err(unsupported(node))
            self.keep_answer(answer, result)
            self.lines.append(`    br label %{done}`)
            self.lines.append(`written_miss{id}_{index}:`)
        for index in 0..found.named.len():
            let candidate = found.named.get(index)
            let wrapper = try self.define_callable_wrapper(candidate, symbol(candidate.module_name, candidate.name), node)
            let matched = self.output(`icmp eq ptr {target}, {wrapper}`)
            self.lines.append(`    br i1 {matched}, label %named_hit{id}_{index}, label %named_miss{id}_{index}`)
            self.lines.append(`named_hit{id}_{index}:`)
            let direct = Node('CallExpression', candidate.name, node.token, node.children)
            let result = try self.emit_resumable_call(direct, candidate)
            self.keep_answer(answer, result)
            self.lines.append(`    br label %{done}`)
            self.lines.append(`named_miss{id}_{index}:`)
        for index in 0..found.methods.len():
            let method = found.methods.get(index)
            let matched = self.output(`icmp eq ptr {target}, {method.thunk}`)
            self.lines.append(`    br i1 {matched}, label %thunk_hit{id}_{index}, label %method_miss{id}_{index}`)
            self.lines.append(`thunk_hit{id}_{index}:`)
            let environment = self.output(`extractvalue {CALLABLE_VALUE} {closure.value}, 1`)
            let shape = `\{ {self.layouts.payload_type(method.receiver)}, ptr \}`
            let stored = self.output(`getelementptr inbounds {shape}, ptr {environment}, i32 0, i32 1`)
            let called = self.output(`load ptr, ptr {stored}`)
            let same = self.output(`icmp eq ptr {called}, {method.target}`)
            self.lines.append(`    br i1 {same}, label %method_hit{id}_{index}, label %method_miss{id}_{index}`)
            self.lines.append(`method_hit{id}_{index}:`)
            let result = try self.run_method_frame(node, method, environment, closure_kind)
            self.keep_answer(answer, result)
            self.lines.append(`    br label %{done}`)
            self.lines.append(`method_miss{id}_{index}:`)
        # Every write of the value is one of the functions above.
        self.lines.append('    call void @llvm.trap()')
        self.lines.append('    unreachable')
        self.lines.append(`{done}:`)
        let value = kind == 'none' ? '' : self.output(`load {self.layouts.llvm_type(kind)}, ptr {answer}`)
        self.release_temporaries(start)
        return Ok(Operand { kind: kind, value: value, owned: self.needs_storage(kind) })

    # The receiver of a method value is in its environment, which the caller holds.
    fn run_method_frame(self, node: Node, method: WrittenMethod, environment: string,
                        closure_kind: string) -> Result[Operand, CodegenError]:
        let frames = self.resumable
        if frames is not ResumableFrames:
            return Err(unsupported(node))
        let received = self.load_element(environment, method.receiver)
        let own = self.entry_slot(self.layouts.payload_type(method.receiver))
        self.lines.append(`    store {self.layouts.payload_type(method.receiver)} {received}, ptr {own}`)
        let hidden = `@method{self.next_label()}`
        self.values.set(hidden, StorageSlot { kind: method.receiver, address: own })
        let parts = callable_parts(closure_kind)
        let call = Node('CallExpression', method.method, node.token, node.children)
        let subject = Node('ClassMemberAccess', hidden, node.token, [call])
        let routine = self.suspension_method(subject, parts.get(parts.len() - 1))
        if routine is not Signature or node.children.len() + 1 != routine.parameter_types.len():
            return Err(unsupported(node))
        for statement in routine.body:
            if not self.resumable_clause(statement, frames):
                return Err(unsupported(node))
        return self.emit_resumable_call(subject, routine)

    # `let f = local` and `let f = object.method` in a frame: a binding that is
    # never written again keeps what its value calls.
    fn alias_frame_value(self, name: string, value: Node) -> None:
        let body = self.source_body
        let slot = self.values.get(name)
        if self.resumable is not ResumableFrames or body is not list[Node] or slot is not StorageSlot:
            return
        if not callable_kind(slot.kind) or not has_callable_user_effects(slot.kind) or self.assigns(body, name):
            return
        if value.kind == 'Identifier':
            let source = self.values.get(value.value)
            if source is StorageSlot:
                let declared = self.local_callables.get(source.address)
                if declared is LocalCallable:
                    self.local_callables.set(slot.address, declared)
            return
        if (value.kind != 'ClassMemberAccess' or value.children.len() != 1 or
            value.children.get(0).kind not in ['Identifier', 'ClassMemberAccess'] or value.children.get(0).children.len() != 0):
            return
        let receiver = self.values.get(value.value)
        if receiver is not StorageSlot or self.layouts.object_layout(receiver.kind) is not LoweredClass:
            return
        # The receiver is the one that the value was made with.
        let hidden = `.method.{name}`
        self.bind(hidden, self.load_slot(receiver, receiver.kind))
        self.method_values.set(slot.address, BoundMethod { receiver: hidden, method: value.children.get(0).value })

    fn frame_method_value_call(self, node: Node, slot: StorageSlot, closure_kind: string) -> Result[Option[Operand], CodegenError]:
        let frames = self.resumable
        let bound = self.method_values.get(slot.address)
        if frames is not ResumableFrames or bound is not BoundMethod:
            return Ok(None)
        for child in node.children:
            if child.kind in ['NamedArgument', 'SpreadExpression']:
                return Ok(None)
        let parts = callable_parts(closure_kind)
        let call = Node('CallExpression', bound.method, node.token, node.children)
        let subject = Node('ClassMemberAccess', bound.receiver, node.token, [call])
        let routine = self.suspension_method(subject, parts.get(parts.len() - 1))
        if routine is not Signature or node.children.len() + 1 != routine.parameter_types.len():
            return Ok(None)
        for statement in routine.body:
            if not self.resumable_clause(statement, frames):
                return Err(unsupported(node))
        let start = self.managed_slots.len()
        let result = try self.emit_resumable_call(subject, routine)
        self.release_temporaries(start)
        return Ok(result)

    fn frame_value_call(self, node: Node, slot: StorageSlot, closure_kind: string) -> bool:
        let frames = self.resumable
        if frames is not ResumableFrames or frames.direct or frames.blocked or node.kind != 'CallExpression':
            return false
        if frames.decorated or node.value not in frames.callables or self.local_callables.contains(slot.address):
            return false
        let lexical = self.local_or_global(node.value)
        if lexical is not StorageSlot or lexical.address != slot.address:
            return false
        for child in node.children:
            if child.kind in ['NamedArgument', 'SpreadExpression']:
                return false
        return not junction_kind(self.node_kind(node))

    fn call_frame_value(self, node: Node, slot: StorageSlot, closure_kind: string) -> Result[Operand, CodegenError]:
        let frames = self.resumable
        if frames is not ResumableFrames:
            return Err(unsupported(node))
        let start = self.managed_slots.len()
        let closure = self.hold_argument(self.load_slot(slot, closure_kind))
        let target = self.output(`extractvalue {CALLABLE_VALUE} {closure.value}, 0`)
        let parts = callable_parts(closure_kind)
        let kind = self.node_kind(node)
        let answer = kind == 'none' ? '' : self.entry_slot(self.layouts.llvm_type(kind))
        let id = self.next_label()
        let done = `indirect_done{id}`
        for index in 0..frames.targets.len():
            let candidate = frames.targets.get(index)
            let label = symbol(candidate.module_name, candidate.name)
            let wrapper = try self.define_callable_wrapper(candidate, label, node)
            let matched = self.output(`icmp eq ptr {target}, {wrapper}`)
            self.lines.append(`    br i1 {matched}, label %indirect_hit{id}_{index}, label %indirect_miss{id}_{index}`)
            self.lines.append(`indirect_hit{id}_{index}:`)
            if (candidate.return_type == kind and parts.len() == candidate.parameter_types.len() + 1 and
                node.children.len() == candidate.parameter_types.len()):
                let direct = Node('CallExpression', candidate.name, node.token, node.children)
                let result = try self.emit_resumable_call(direct, candidate)
                self.keep_answer(answer, result)
                self.lines.append(`    br label %{done}`)
            else:
                # Callable types are invariant, so no value of this type is this function.
                self.lines.append('    call void @llvm.trap()')
                self.lines.append('    unreachable')
            self.lines.append(`indirect_miss{id}_{index}:`)
        frames.direct := true
        let result = try self.call_value(node, slot, closure_kind)
        frames.direct := false
        self.keep_answer(answer, result)
        self.lines.append(`    br label %{done}`)
        self.lines.append(`{done}:`)
        let value = kind == 'none' ? '' : self.output(`load {self.layouts.llvm_type(kind)}, ptr {answer}`)
        self.release_temporaries(start)
        return Ok(Operand { kind: kind, value: value, owned: self.needs_storage(kind) })

    fn keep_answer(self, answer: string, result: Operand) -> None:
        if answer == '':
            return
        let value = self.needs_storage(result.kind) and not result.owned ? self.retain(result) : result.value
        self.lines.append(`    store {self.layouts.llvm_type(result.kind)} {value}, ptr {answer}`)
