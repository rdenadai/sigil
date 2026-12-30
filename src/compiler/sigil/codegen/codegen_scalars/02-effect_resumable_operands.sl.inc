    # A suspension drops every value that its statement already computed. The
    # operands that run before a request are therefore evaluated first, in
    # source order, and held in slots of the frame. The statement then reads
    # them from there, so the order of evaluation stays the same.
    fn resumable_root(self, node: Node) -> Option[Node]:
        if node.kind in ['CallExpression', 'ClassMemberAccess']:
            return node
        if node.children.len() == 0:
            return None
        if node.kind == 'VariableDeclaration':
            return node.children.get(node.children.len() - 1)
        if node.kind == 'ReturnStatement':
            return node.children.get(0)
        if node.kind == 'ConditionalStatement':
            let branch = node.children.get(0)
            return branch.kind == 'IfStatement' ? branch.children.get(0) : None
        if node.kind != 'AssignmentExpression' or node.children.len() != 2:
            return None
        let target = node.children.get(0)
        if node.token.kind != ':=' and (target.kind != 'Identifier' or self.resumable_global(target.value)):
            return None
        return node.children.get(1)

    fn resumable_global(self, name: string) -> bool:
        return self.global_slots.contains(qualified(self.scope, name))

    fn held_operand(self, node: Node) -> Option[HeldOperand]:
        for held in self.resumable_held:
            if held.node.kind == node.kind and held.node.token == node.token and held.node.value == node.value:
                return held
        return None

    fn resumable_statement(self, node: Node, frames: ResumableFrames) -> bool:
        let root = self.resumable_root(node)
        if root is not Node or self.resumable_node(root, frames, true):
            return self.resumable_node(node, frames, true)
        let found: list[Node] = []
        if self.early_operands(root, frames, found) != 1:
            return false
        for item in found:
            if not self.resumable_node(item, frames, true):
                return false
        self.resumable_needs_hold := true
        let start = self.resumable_held.len()
        for item in found:
            self.resumable_held.append(HeldOperand(item, '', Operand { kind: 'none', value: '0' }))
        let accepted = self.resumable_statement(node, frames)
        loop self.resumable_held.len() > start:
            let _ = self.resumable_held.pop()
        return accepted

    # The operands to hold, ending with the first request: 0 when nothing below
    # this node suspends, 1 when the list is complete, 2 when an operand cannot
    # move ahead of the statement.
    fn early_operands(self, node: Node, frames: ResumableFrames, found: list[Node]) -> int64:
        if self.held_operand(node) is HeldOperand:
            return 0
        if not self.resumable_performs(node, frames, {}):
            if not self.resumable_constant(node):
                found.append(node)
            return 0
        let operands: list[Node] = []
        let request = false
        if node.kind == 'PerformExpression':
            request := self.effect_key(node.children.get(node.children.len() - 1)) in frames.keys
            for index in 0..(node.children.len() - 1):
                operands.append(node.children.get(index))
        else if node.kind == 'CallExpression':
            if self.resumable_global(node.value):
                return 2
            request := true
            operands := node.children
        else if node.kind == 'ClassMemberAccess' and node.children.len() == 1:
            let call = node.children.get(0)
            if call.kind != 'CallExpression' or self.resumable_global(node.value):
                return 2
            request := true
            operands := call.children
        else if node.kind == 'LogicalExpression' and not short_circuit(node):
            operands := node.children
        else if node.kind in ['BinaryExpression', 'UnaryExpression', 'ListLiteral', 'TupleLiteral', 'IndexExpression',
                              'StringTemplate']:
            operands := node.children
        else if node.kind in ['LogicalExpression', 'TernaryExpression', 'CoalesceExpression']:
            # Only the first operand always runs.
            return self.early_operands(node.children.get(0), frames, found) == 1 ? 1 : 2
        else:
            return 2
        let mark = found.len()
        for operand in operands:
            if operand.kind == 'TypeArguments':
                continue
            if operand.kind in ['NamedArgument', 'SpreadExpression']:
                return 2
            # A template formats each part before it evaluates the next one.
            if node.kind == 'StringTemplate' and not self.resumable_fixed_text(operand, frames):
                return 2
            let located = self.early_operands(operand, frames, found)
            if located != 0:
                return located
        if not request:
            return 2
        loop found.len() > mark:
            let _ = found.pop()
        found.append(node)
        return 1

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

    fn held_statement(self, node: Node, root: Node) -> Result[bool, CodegenError]:
        let frames = self.resumable
        if frames is not ResumableFrames:
            return Err(unsupported(node))
        let found: list[Node] = []
        if self.early_operands(root, frames, found) != 1:
            return Err(unsupported(node))
        let start = self.resumable_held.len()
        for item in found:
            let operand = try self.expression(item)
            let ty = self.layouts.llvm_type(operand.kind)
            let slot = ''
            if operand.kind != 'none' and self.needs_storage(operand.kind):
                let value = operand.owned ? operand.value : self.retain(operand)
                slot := self.hold_temporary(Operand { ...operand, value: value, owned: true })
            else if operand.kind != 'none':
                slot := self.entry_slot(ty)
                self.lines.append(`    store {ty} {operand.value}, ptr {slot}`)
            self.resumable_held.append(HeldOperand(item, slot, operand))
        let finished = try self.statement(node)
        loop self.resumable_held.len() > start:
            let held = self.resumable_held.remove(self.resumable_held.len() - 1)
            # An operand that the statement did not read here would run twice.
            if not held.used:
                return Err(unsupported(node))
            if held.operand.kind == 'none' or not self.needs_storage(held.operand.kind):
                continue
            for index in 0..self.managed_slots.len():
                if self.managed_slots.get(index).address == held.slot:
                    if not finished:
                        let ty = self.layouts.llvm_type(held.operand.kind)
                        let value = self.output(`load {ty}, ptr {held.slot}`)
                        self.release(Operand { ...held.operand, value: value, owned: true })
                    let _ = self.managed_slots.remove(index)
                    break
        return Ok(finished)

    fn read_held(self, held: HeldOperand) -> Operand:
        held.used := true
        if held.operand.kind == 'none':
            return held.operand
        let value = self.output(`load {self.layouts.llvm_type(held.operand.kind)}, ptr {held.slot}`)
        return Operand { ...held.operand, value: value, owned: false }
