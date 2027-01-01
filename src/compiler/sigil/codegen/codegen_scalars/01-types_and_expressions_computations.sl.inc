# A point where a resumable function leaves: a perform, or a call that runs in
# the child frame that `child` holds.
class ResumableState:
    pub slots: list[StorageSlot]
    pub callee: string = ''
    pub child: string = ''

    fn new(slots: list[StorageSlot], callee: string = '', child: string = ''):
        self.slots = slots
        self.callee := callee
        self.child := child

fn short_circuit(node: Node) -> bool:
    return node.kind == 'LogicalExpression' and node.token.value in ['and', 'or']

fn contains_loop(nodes: list[Node]) -> bool:
    for node in nodes:
        if node.kind in ['ForStatement', 'LoopStatement'] or contains_loop(node.children):
            return true
    return false

fn contains_handle(node: Node) -> bool:
    if node.kind == 'HandleExpression':
        return true
    for child in node.children:
        if contains_handle(child):
            return true
    return false

fn spill_slot(name: string) -> string:
    return `%spill.{name.replace('%', '')}`

# The type of an instruction that yields a number or a flag, or nothing.
fn scalar_result(instruction: string) -> string:
    let words = instruction.split(' ')
    let operation = words.get(0)
    if operation in ['icmp', 'fcmp']:
        return 'i1'
    let found = ''
    if operation in ['sext', 'zext', 'trunc', 'sitofp', 'uitofp', 'fptosi', 'fptoui', 'fpext', 'fptrunc', 'ptrtoint',
                     'bitcast']:
        found := words.get(words.len() - 1)
    else if operation == 'load':
        found := words.get(1).replace(',', '')
    else if operation in ['add', 'sub', 'mul', 'sdiv', 'udiv', 'srem', 'urem', 'and', 'or', 'xor', 'shl', 'ashr',
                          'lshr', 'fadd', 'fsub', 'fmul', 'fdiv', 'frem', 'fneg', 'call']:
        for index in 1..words.len():
            if words.get(index) not in ['nsw', 'nuw', 'exact', 'fast']:
                found := words.get(index)
                break
    else if operation == 'extractvalue':
        for kind in ['i8', 'i16', 'i32', 'i64']:
            if instruction.starts_with(`extractvalue \{ {kind}, i1 \} `):
                found := instruction.ends_with(', 0') ? kind : 'i1'
    return found in ['i1', 'i8', 'i16', 'i32', 'i64', 'i128', 'float', 'double'] ? found : ''

fn local_names(line: string) -> list[string]:
    let names: list[string] = []
    let parts = line.split('%')
    for index in 1..parts.len():
        let name = parts.get(index)
        for mark in [',', ' ', ')', ']', '}']:
            name := name.split(mark).get(0)
        names.append(`%{name}`)
    return names

fn replace_local(line: string, name: string, value: string) -> string:
    let parts = line.split('%')
    let result = parts.get(0)
    for index in 1..parts.len():
        let part = parts.get(index)
        let first = part
        for mark in [',', ' ', ')', ']', '}']:
            first := first.split(mark).get(0)
        if `%{first}` != name:
            result := `{result}%{part}`
            continue
        let rest = part.split(first)
        let tail = rest.get(1)
        for position in 2..rest.len():
            tail := `{tail}{first}{rest.get(position)}`
        result := `{result}{value}{tail}`
    return result

fn reached_blocks(successors: list[list[int64]], entries: list[int64], without: int64) -> set[int64]:
    let reached: set[int64] = {}
    let pending: list[int64] = entries.clone()
    loop pending.len() != 0:
        let block = pending.remove(pending.len() - 1)
        if block != without and block not in reached:
            reached.add(block)
            for next in successors.get(block):
                pending.append(next)
    return reached

# A value that its statement computed before a request.
class HeldOperand:
    pub node: Node
    pub slot: string
    pub operand: Operand
    pub used: bool = false

    fn new(node: Node, slot: string, operand: Operand):
        self.node = node
        self.slot = slot
        self.operand = operand

# A local function that a parameter of a frame routine is known to hold.
class BoundCallable:
    pub declared: LocalCallable
    pub captures: LocalCaptures
    # The local functions among what it captured, by name.
    pub inner: map[string, BoundCallable]

    fn new(declared: LocalCallable, captures: LocalCaptures, inner: map[string, BoundCallable]):
        self.declared = declared
        self.captures = captures
        self.inner = inner

# A method value that a write can give: the thunk of its value, the method
# that the thunk calls, and the receiver type.
class WrittenMethod:
    pub receiver: string
    pub method: string
    pub thunk: string
    pub target: string

    fn new(receiver: string, method: string, thunk: string, target: string):
        self.receiver = receiver
        self.method = method
        self.thunk = thunk
        self.target = target

# The functions that the writes of one value can give it.
class WrittenCallables:
    pub closures: list[BoundCallable]
    pub named: list[Signature]
    pub methods: list[WrittenMethod]

    fn new(closures: list[BoundCallable], named: list[Signature], methods: list[WrittenMethod]):
        self.closures = closures
        self.named = named
        self.methods = methods

    fn add_closure(self, held: BoundCallable) -> None:
        for known in self.closures:
            if known.declared.label == held.declared.label:
                return
        self.closures.append(held)

    fn add_method(self, method: WrittenMethod) -> None:
        for known in self.methods:
            if known.thunk == method.thunk and known.target == method.target:
                return
        self.methods.append(method)

# A method value that was made in a frame: the local that keeps its receiver.
record BoundMethod:
    receiver: string
    method: string

class ResumableFrames:
    # By routine label and parameter name.
    pub bound: map[string, map[string, WrittenCallables]] = {}
    pub keys: list[string] = []
    pub effects: set[string] = {}
    pub unframed: bool = false
    pub operations: list[Signature] = []
    pub states: list[ResumableState] = []
    pub emitted: set[string] = {}
    pub root: string = ''
    # The named functions that a value of a suspending type can be.
    pub targets: list[Signature] = []
    pub callables: set[string] = {}
    # The local functions whose calls can suspend.
    pub closures: set[string] = {}
    pub blocked: bool = false
    pub decorated: bool = false
    pub direct: bool = false

    fn new():
        self.keys := []


    # The same operations, for the states of one more function.
    fn nested(self) -> ResumableFrames:
        let other = ResumableFrames()
        other.keys := self.keys
        other.effects := self.effects
        other.operations := self.operations
        other.emitted := self.emitted
        other.root := self.root
        other.targets := self.targets
        other.callables := self.callables
        other.closures := self.closures
        other.bound := self.bound
        other.blocked := self.blocked
        other.decorated := self.decorated
        return other

class IndirectComputation:
    pub routine: Signature
    pub subject: Node

    fn new(routine: Signature, subject: Node):
        self.routine = routine
        self.subject = subject

class ResumableShape:
    pub type_name: string
    pub size: string
    pub fields: map[string, int64]

    fn new(type_name: string, size: string, fields: map[string, int64]):
        self.type_name = type_name
        self.size = size
        self.fields = fields

    fn addresses(self, frame: string) -> list[string]:
        let lines: list[string] = []
        for name, index in self.fields:
            lines.append(`    {name} = getelementptr inbounds {self.type_name}, ptr {frame}, i32 0, i32 {index}`)
        return lines

class ScalarFunction:
    lines: list[string] = []
    allocations: list[string] = []
    managed_slots: list[StorageSlot] = []
    constants: map[string, string]
    loops: list[LoopLabels] = []
    try_frames: list[TryFrame] = []
    pending_exits: list[ControlExit] = []
    effect_exits: list[EffectExit] = []
    effect_handlers: string = 'null'
    effect_signal: string = 'null'
    postconditions: list[Node] = []
    postcondition_values: map[string, StorageSlot] = {}
    inherited_postconditions: list[string] = []
    original_method_parameters: list[StorageSlot] = []
    measure_group: string = ''
    current_measure: string = ''
    tail_label: string = ''
    tail_proved: set[int64] = {}
    tail_checks: bool = false
    # The function has a second entry for the calls of which the checks at entry are proven.
    proven_entry: bool = false
    # Set while a loop's measure is computed to compare it: the proofs of that place are its own.
    trap_copy: string = ''
    tail_sites: list[Node] = []
    tail_arguments: map[int64, list[string]] = {}
    tail_returns: map[int64, string] = {}
    effect_returns: bool = false
    effect_clause_output: Option[EffectClauseOutput] = None
    effect_resumption: Option[EffectResumption] = None
    resumable: Option[ResumableFrames] = None
    staged_abort: string = ''
    feedback_tail: Option[Node] = None
    consuming_resumes: set[string] = {}
    # The code after a request that a lowering split off. A `finally` around it
    # can be written apart from the statements, where frames do not see it.
    split_remainder: bool = false
    replaced_call: Option[Token] = None
    forwarded_value: Option[Operand] = None
    replaced_perform: Option[Token] = None
    performed_value: string = ''
    effect_catch_kind: string = ''
    values: map[string, StorageSlot] = {}
    local_callables: map[string, LocalCallable] = {}
    # What a parameter of a frame routine can hold, when it is not one known function.
    written_callables: map[string, WrittenCallables] = {}
    # The slot of each local function by name, also after its block ended.
    declared_closures: map[string, StorageSlot] = {}
    # What each local function captured, by its label.
    closure_captures: map[string, LocalCaptures] = {}
    closure_inner: map[string, map[string, BoundCallable]] = {}
    # By the storage address of the value.
    method_values: map[string, BoundMethod] = {}
    effect_lambdas: map[string, Signature] = {}
    effect_receivers: map[string, string] = {}
    effect_factory_bindings: set[string] = {}
    source_body: Option[list[Node]] = None
    global_slots: map[string, StorageSlot]
    returns: string = ''
    generator_kind: string = ''
    constructing: bool = false
    constructor_chain: Option[ConstructorChain] = None
    in_task_body: bool = false
    task_scopes: list[string] = []
    constructor_exit: string = ''
    constructor_scope: int64 = 0
    entry: bool = false
    kinds: map[string, Annotation] = {}
    comptime_slots: map[string, ConstantValue] = {}
    specializations: map[string, SpecializedCall] = {}
    substitutions: map[string, string] = {}
    specialized_label: string = ''
    contract_caller: string = 'null'
    layouts: LoweredTypes
    scope: string = ''
    source_label: string = ''
    unit: CompileUnit
    signatures: map[string, Signature]
    element_types: set[string]
    native_declarations: map[string, string]
    cursor: int64 = 0

    fn new(unit: CompileUnit, signatures: map[string, Signature], constants: map[string, string],
           layouts: LoweredTypes, element_types: set[string], native_declarations: map[string, string],
           global_slots: map[string, StorageSlot]):
        self.layouts = layouts
        self.scope := unit.analysis.module_name
        self.source_label := `.source.{encoding.hex(encoding.utf8(unit.filename))}`
        self.signatures = signatures
        self.constants = constants
        self.element_types = element_types
        self.native_declarations = native_declarations
        self.global_slots = global_slots
        self.unit = unit
        if self.source_label not in self.constants:
            self.constants.set(self.source_label, self.diagnostic_filename(unit.filename))
        let indexed = layouts.annotation_indices.get(self.scope)
        if indexed is map[string, Annotation]:
            self.kinds := indexed
        else:
            # All functions from a module read the same annotations.
            for annotation in unit.analysis.annotations:
                let id = key(annotation.kind, annotation.token, annotation.value)
                # The Python bridge records the storage conversion as a
                # second annotation. Native declarations already call
                # convert, so preserve the producer's actual item type.
                if annotation.reference_module == '@iterator-conversion' and self.kinds.get(id) is not None:
                    continue
                if annotation.reference_module != '' or annotation.selects_member or self.kinds.get(id) is None:
                    self.kinds.set(id, annotation)
            layouts.annotation_indices.set(self.scope, self.kinds)
        let specialized = layouts.specialization_indices.get(self.scope)
        if specialized is map[string, SpecializedCall]:
            self.specializations := specialized
        else:
            for call in unit.analysis.specialized_calls:
                self.specializations.set(key(call.kind, call.token, call.value), call)
            layouts.specialization_indices.set(self.scope, self.specializations)

    fn next_label(self) -> string:
        self.cursor += 1
        return self.cursor.to_string()

    fn output(self, instruction: string) -> string:
        let result = `%v{self.next_label()}`
        self.lines.append(`    {result} = {instruction}`)
        return result

    fn checked(self, operation: string, kind: string, left: string, right: string, token: Token) -> string:
        let ty = self.layouts.llvm_type(kind)
        let pair_type = `\{ {ty}, i1 \}`
        let pair = self.output(`call {pair_type} @llvm.{operation}.with.overflow.{ty}({ty} {left}, {ty} {right})`)
        let value = self.output(`extractvalue {pair_type} {pair}, 0`)
        let overflow = self.output(`extractvalue {pair_type} {pair}, 1`)
        self.guard(overflow, '.integer_overflow', token)
        return value

    fn guard(self, predicate: string, reason: string, token: Token) -> None:
        let label = self.next_label()
        self.lines.append(`    br i1 {predicate}, label %trap{label}, label %continue{label}`)
        self.lines.append(`trap{label}:`)
        self.trap(reason, token)
        self.lines.append(`continue{label}:`)

    fn trap(self, reason: string, token: Token) -> None:
        let place = (token.line << 32) | token.column
        self.lines.append(`    call void @sigil_trap_report(ptr @{reason}, ptr @{self.source_label}, i64 {place})`)
        self.lines.append('    call void @sigil_stop(i32 -2)')
        self.lines.append('    unreachable')

    fn node_kind(self, node: Node) -> string:
        let info = self.kinds.get(key(node.kind, node.token, node.value))
        return info is Annotation ? self.resolve_kind(info.inferred) : ''

    fn resolve_kind(self, kind: string) -> string:
        return self.substitutions.len() == 0 ? kind : self.unit.analysis.records.substitute(kind, self.substitutions)

    fn local_or_global(self, name: string) -> Option[StorageSlot]:
        let lexical = self.values.get(name)
        return lexical is StorageSlot ? lexical : self.global_slots.get(qualified(self.scope, name))

    fn referenced_global(self, node: Node) -> Option[StorageSlot]:
        let info = self.kinds.get(key(node.kind, node.token, node.value))
        if info is Annotation and info.reference_module != '' and not info.reference_module.starts_with('@'):
            return self.global_slots.get(qualified(info.reference_module, info.reference_name))
        if info is Annotation and info.reference_module in ['@static-field', '@static-chain', '@static-target']:
            let owner = self.unit.analysis.classes.get(info.reference_name)
            if owner is ClassLayout:
                let name = static_field_name(owner.name, info.variant)
                return self.global_slots.get(qualified(owner.module_name, name))
        return None

    # A callback (including hash or equals inside a collection operation)
    # can replace a module binding before its current value is consumed.
    # Keep the selected payload alive, leaving lvalue loads borrowed.
    fn read_expression_slot(self, stored: StorageSlot, narrowed: string) -> Operand:
        let value = self.load_slot(stored, narrowed)
        if stored.address.starts_with('@.sigil_global_') and self.needs_storage(value.kind):
            return Operand { ...value, value: self.retain(value), owned: true }
        return value

    fn load_slot(self, stored: StorageSlot, narrowed: string) -> Operand:
        let ty = self.layouts.payload_type(stored.kind)
        let loaded = self.output(`load {ty}, ptr {stored.address}`)
        let original = Operand { kind: stored.kind, value: loaded }
        let source = original
        # A sequence of presence tests can expose several nested payloads
        # before the final union tag or protocol witness is selected.
        loop narrowed != '' and source.kind != narrowed:
            let member = self.union_payload(source, narrowed)
            if member.kind != source.kind:
                return member
            let payload = option_part(source.kind)
            if payload == '':
                if (self.layouts.protocol_layout(source.kind) is LoweredProtocol and
                    (self.layouts.record_layout(narrowed) is LoweredRecord or self.layouts.object_layout(narrowed) is LoweredClass)):
                    return self.protocol_unbox(source, narrowed)
                return original
            let value = self.output(`extractvalue {self.layouts.payload_type(source.kind)} {source.value}, 1`)
            source := Operand { kind: payload, value: value }
        return source

    fn convert(self, operand: Operand, target: string, node: Node) -> Result[Operand, CodegenError]:
        if operand.kind == target:
            return Ok(target == 'none' ? Operand { kind: target, value: '0' } : operand)
        if (operand.kind.starts_with('.refined.') and
            (target == refinement_storage(operand.kind) or
             target.starts_with('.refined.') and self.unit.analysis.records.accepts(target, operand.kind))):
            return Ok(Operand { ...operand, kind: target })
        if target == 'bool' and junction_kind(operand.kind):
            return self.collapse_junction(operand, node)
        if junction_kind(operand.kind) and junction_kind(target):
            return self.retype_junction(operand, target, node)
        if callable_kind(operand.kind) and callable_kind(target):
            return Ok(Operand { ...operand, kind: target })
        if not target.starts_with('.refined.') and fixed_tuple_kind(operand.kind) and fixed_tuple_kind(target):
            if tuple_parts(operand.kind) == tuple_parts(target):
                return Ok(Operand { ...operand, kind: target })
            return self.convert_fixed_tuple(operand, target, node)
        if operand.kind.contains('.refined.') and self.unit.analysis.records.widens_refined_record(target, operand.kind):
            return self.widen_refined_record(operand, target, node)
        if operand.kind.starts_with('Union['):
            return self.convert_union(operand, target, node)
        if target.starts_with('Union['):
            return self.inject_union(operand, target, node)
        if matrix_element_kind(target) != '' and scalar(operand.kind):
            let annotation = self.kinds.get(key(node.kind, node.token, node.value))
            if annotation is Annotation and annotation.reference_module == '@matrix-scalar':
                return self.matrix_from_scalar(operand, target, node)
        let protocol_layout = self.layouts.protocol_layout(target)
        if protocol_layout is LoweredProtocol:
            return self.convert_protocol(operand, target, protocol_layout, node)
        if option_part(target) != '':
            return self.convert_option(operand, target, node)
        if target.starts_with('Result[') and operand.kind.starts_with('Result['):
            return self.convert_result(operand, target, node)
        if variadic_tuple_element(target) != '' and operand.kind.starts_with('tuple['):
            return self.widen_fixed_tuple(operand, target, node)
        let family = self.layouts.reference_family(target)
        if family == 'range' and self.layouts.reference_family(operand.kind) == 'range':
            if target != 'range[int64]' and operand.kind != 'range[int64]':
                return Ok(Operand { ...operand, kind: target })
            return Ok(self.materialize_range(self.range_operand_bounds(operand), target))
        if family in ['map', 'list', 'array', 'set', 'iterator', 'tuple'] and self.layouts.reference_family(operand.kind) == family:
            return self.retype_container(operand, target, family, node)
        if target.contains('[') and self.unit.analysis.records.base(operand.kind) == self.unit.analysis.records.base(target):
            let source_layout = self.layouts.record_layout(operand.kind)
            let destination = self.layouts.record_layout(target)
            if source_layout is LoweredRecord and destination is LoweredRecord:
                let parts: list[string] = []
                let fields: list[string] = []
                for field in source_layout.fields:
                    parts.append(field.kind)
                for field in destination.fields:
                    fields.append(field.kind)
                return self.convert_product(operand, target, parts, fields, node)
        let value = try self.coerce(operand, target, node)
        return Ok(Operand { kind: target, value: value, owned: operand.owned })

    fn coerce(self, operand: Operand, target: string, node: Node) -> Result[string, CodegenError]:
        if operand.kind == target:
            return Ok(operand.value)
        if target.starts_with('.refined.'):
            if self.unit.analysis.records.accepts(target, operand.kind):
                return Ok(operand.value)
            return Err(unsupported(node))
        if operand.kind.starts_with('.refined.'):
            return self.coerce(Operand { ...operand, kind: refinement_storage(operand.kind) }, target, node)
        if target == 'complex':
            let real = try self.coerce(operand, 'float64', node)
            return Ok(self.pack_complex(real, '0.0'))
        let source_class = self.layouts.object_layout(operand.kind)
        if source_class is LoweredClass and (target == 'object' or source_class.source.order.contains(target)):
            return Ok(operand.value)
        if operand.kind == 'string' or target == 'string':
            return Err(unsupported(node))
        let original = width(operand.kind)
        let next = width(target)
        if original == 0 or next == 0:
            return Err(unsupported(node))
        let from_type = self.layouts.llvm_type(operand.kind)
        let to_type = self.layouts.llvm_type(target)
        if floating(target):
            let conversion = (floating(operand.kind) ? (original < next ? 'fpext' : 'fptrunc') :
                              (signed(operand.kind) ? 'sitofp' : 'uitofp'))
            return Ok(self.output(`{conversion} {from_type} {operand.value} to {to_type}`))
        if floating(operand.kind):
            return Err(unsupported(node))
        if original == next:
            return Ok(operand.value)
        if original < next:
            let extension = signed(operand.kind) ? 'sext' : 'zext'
            return Ok(self.output(`{extension} {from_type} {operand.value} to {to_type}`))
        if signed_integer_literal(node) is None:
            # The analyzer proved that this constant fits the destination.
            # Evaluate at source width and check the round trip before storage.
            if (node.kind not in ['Identifier', 'UnaryExpression', 'BinaryExpression', 'ComptimeExpression'] or
                not signed(target) or not signed(operand.kind)):
                return Err(unsupported(node))
            let narrowed = self.output(`trunc {from_type} {operand.value} to {to_type}`)
            let restored = self.output(`sext {to_type} {narrowed} to {from_type}`)
            self.guard(self.output(`icmp ne {from_type} {restored}, {operand.value}`), '.integer_overflow', node.token)
            return Ok(narrowed)
        return Ok(self.output(`trunc {from_type} {operand.value} to {to_type}`))
