    fn constant_class(self, name: string) -> Option[ClassLayout]:
        let canonical = self.records.class_types.get(name, name)
        let layout = self.records.class_layouts.get(canonical)
        return layout is ClassLayout ? layout : self.object_classes.get(canonical)

    fn constant_object_index(self, receiver: ConstantValue, name: string) -> int64:
        for index in 0..receiver.fields.len():
            if receiver.fields.get(index) == name:
                return index
        return -1

    fn constant_constructor(self, node: Node, layout: ClassLayout, caller: ConstantScope,
                            depth: int64) -> Result[ConstantValue, ConstantProblem]:
        if layout.is_abstract or layout.generics.names.len() != 0:
            return Err(unsupported(node))
        # Base methods run in their own module and can still dispatch on the derived receiver.
        self.object_classes.set(layout.name, layout)
        let receiver = ConstantValue(layout.name)
        let order = layout.order.len()
        loop order > 0:
            order -= 1
            let owner = self.constant_class(layout.order.get(order))
            if owner is not ClassLayout:
                return Err(unsupported(node))
            if owner.bases.len() > 1:
                return Err(unsupported(node))
            self.object_classes.set(owner.name, owner)
            try self.constant_initialize_fields(receiver, owner, depth + 1)
        try self.constant_initialize_object(node, receiver, layout, caller, depth + 1)
        for field in receiver.items:
            if field.kind == '@uninitialized':
                return Err(constant_failure('a compile-time class field was never initialized'))
        return Ok(receiver)

    fn constant_initialize_fields(self, receiver: ConstantValue, owner: ClassLayout,
                                  depth: int64) -> Result[None, ConstantProblem]:
        let locals = ConstantScope({'self': receiver}, self.comptime_globals(owner.module_name))
        for member in owner.node.children:
            if member.kind != 'ClassAttribute':
                continue
            for name, field in owner.fields:
                if name != member.value:
                    continue
                let kind = field.kind
                let value = ConstantValue(self.records.base(kind) == 'Option' ? kind : '@uninitialized')
                if field.initialized:
                    let initializer = member.children.get(member.children.get(0).kind == 'TypeAnnotation' ? 1 : 0)
                    value := try self.constant_default_value(initializer, kind, owner.module_name, locals, depth + 1)
                let slot = self.constant_object_index(receiver, member.value)
                if slot < 0:
                    receiver.fields.append(member.value)
                    receiver.items.append(value)
                else:
                    receiver.items.set(slot, value)
                break
        return Ok(None)

    fn constant_default_value(self, initializer: Node, kind: string, module_name: string, locals: ConstantScope,
                              depth: int64) -> Result[ConstantValue, ConstantProblem]:
        let previous = self.comptime_module
        self.enter_comptime_module(module_name)
        let result = self.constant_typed_expression(initializer, kind, locals, depth)
        self.enter_comptime_module(previous)
        return result

    fn constant_typed_expression(self, node: Node, kind: string, locals: ConstantScope,
                                 depth: int64) -> Result[ConstantValue, ConstantProblem]:
        return self.coerce_constant(kind, try self.evaluate(node, locals, depth, kind), depth)

    fn constant_initialize_object(self, node: Node, receiver: ConstantValue, owner: ClassLayout, caller: ConstantScope,
                                  depth: int64) -> Result[None, ConstantProblem]:
        self.steps += 1
        if self.exhausted() or depth > MAX_DEPTH:
            return Err(step_limit())
        let method = owner.methods.get('new')
        let parent = owner.bases.len() == 1 ? self.constant_class(owner.bases.get(0)) : None
        if method is ClassMethod:
            if not method.synthetic:
                let _ = try self.constant_invoke_method(node, receiver, owner, method, caller, depth + 1, constructor=true)
                return Ok(None)
        if parent is ClassLayout:
            try self.constant_initialize_object(node, receiver, parent, caller, depth + 1)
        else if node.children.len() != 0:
            return Err(unsupported(node))
        return Ok(None)

    fn constant_super(self, node: Node, caller: ConstantScope, depth: int64) -> Result[ConstantValue, ConstantProblem]:
        let scope = caller.owner('self')
        if scope is not ConstantScope:
            return Err(unsupported(node))
        if not scope.constructing:
            return Err(unsupported(node))
        let receiver = scope.value('self')
        let owner = self.constant_class(scope.method_class)
        if receiver is not ConstantValue:
            return Err(unsupported(node))
        if owner is not ClassLayout:
            return Err(unsupported(node))
        let parent = owner.bases.len() == 1 ? self.constant_class(owner.bases.get(0)) : None
        if parent is not ClassLayout:
            return Err(unsupported(node))
        try self.constant_initialize_object(node, receiver, parent, caller, depth + 1)
        return Ok(ConstantValue('none'))

    fn constant_super_member(self, node: Node, caller: ConstantScope, depth: int64) -> Result[ConstantValue, ConstantProblem]:
        let scope = caller.owner('self')
        if scope is not ConstantScope:
            return Err(unsupported(node))
        let receiver = scope.value('self')
        let owner = self.constant_class(scope.method_class)
        if receiver is not ConstantValue:
            return Err(unsupported(node))
        if owner is not ClassLayout:
            return Err(unsupported(node))
        let member = node.children.get(0)
        if owner.bases.len() != 1 or member.kind != 'CallExpression':
            return Err(unsupported(node))
        let parent = self.constant_class(owner.bases.get(0))
        if parent is not ClassLayout:
            return Err(unsupported(node))
        return self.constant_object_member(receiver, parent, member, caller, depth + 1, scope.writable)

    fn constant_object_member(self, receiver: ConstantValue, layout: ClassLayout, member: Node, caller: ConstantScope,
                              depth: int64, writable: bool) -> Result[ConstantValue, ConstantProblem]:
        if member.kind == 'CallExpression':
            for name in layout.order:
                let owner = self.constant_class(name)
                if owner is ClassLayout:
                    let method = owner.methods.get(member.value)
                    if method is ClassMethod:
                        if method.is_static or member.value == 'new':
                            continue
                        if not writable or receiver.frozen:
                            return Err(effectful())
                        return self.constant_invoke_method(member, receiver, owner, method, caller, depth + 1)
            return Err(unsupported(member))
        if member.kind != 'ClassMemberAccess':
            return Err(unsupported(member))
        let slot = self.constant_object_index(receiver, member.value)
        if slot < 0:
            return Err(unsupported(member))
        let value = receiver.items.get(slot)
        if value.kind == '@uninitialized':
            return Err(constant_failure('read of an uninitialized compile-time class field'))
        if member.children.len() == 1:
            return self.member_call(value, member.children.get(0), caller, depth + 1, writable and not receiver.frozen)
        return Ok(value)

    fn constant_invoke_method(self, node: Node, receiver: ConstantValue, owner: ClassLayout, method: ClassMethod,
                              caller: ConstantScope, depth: int64, constructor: bool = false) -> Result[ConstantValue, ConstantProblem]:
        self.steps += 1
        if self.exhausted() or depth > MAX_DEPTH:
            return Err(step_limit())
        let signature = method.signature
        if signature.asynchronous or signature.blocking or signature.effects.len() != 0:
            return Err(effectful())
        if signature.generics.names.len() != 0 or owner.generics.names.len() != 0 or method.is_abstract or method.derived != '':
            return Err(unsupported(node))

        let locals = ConstantScope({'self': receiver}, self.comptime_globals(owner.module_name))
        locals.method_class := owner.name
        locals.constructing := constructor
        let provided: set[int64] = {}
        let parameters = signature.parameters
        for index in 0..node.children.len():
            let argument = node.children.get(index)
            let value = argument
            let position = index
            if argument.kind == 'NamedArgument':
                position := -1
                for offset in 0..parameters.len():
                    if parameters.get(offset).value == argument.value:
                        position := offset
                        break
                value := argument.children.get(0)
            if position < 0 or position >= parameters.len() or not provided.add(position):
                return Err(unsupported(argument))
            let kind = signature.parameter_types.get(position)
            locals.values.set(parameters.get(position).value, try self.constant_typed_expression(value, kind, caller, depth + 1))

        let previous = self.comptime_module
        self.enter_comptime_module(owner.module_name)
        let outcome = self.constant_method_body(node, owner, signature, locals, provided, depth + 1, constructor)
        self.enter_comptime_module(previous)
        return outcome

    fn constant_method_body(self, node: Node, owner: ClassLayout, signature: Signature,
                            locals: ConstantScope, provided: set[int64], depth: int64,
                            constructor: bool) -> Result[ConstantValue, ConstantProblem]:
        for index in 0..signature.parameters.len():
            if provided.contains(index):
                continue
            let parameter = signature.parameters.get(index)
            if parameter.children.len() != 2:
                return Err(unsupported(node))
            let kind = signature.parameter_types.get(index)
            locals.values.set(parameter.value, try self.constant_typed_expression(parameter.children.get(1), kind, locals, depth + 1))

        if owner.module_name == 'std.formats.regex' and signature.pure:
            let receiver = locals.values.get('self')
            if receiver is ConstantValue:
                if owner.node.value == 'Regex' and signature.name == 'find':
                    let text = locals.values.get('text')
                    if text is ConstantValue:
                        return self.constant_regex_find(node, receiver, text, signature.return_type)
                if owner.node.value == 'Match' and signature.name in ['start', 'end', 'text']:
                    return self.constant_regex_location(node, receiver, signature.name)

        if constructor and owner.bases.len() == 1:
            let first = signature.body.len() == 0 ? None : signature.body.get(0)
            let explicit = first is Node ? first.kind == 'CallExpression' and first.value == 'super' : false
            if not explicit:
                let call = Node('CallExpression', 'super', node.token, [])
                let _ = try self.constant_super(call, locals, depth + 1)
        let returns = constructor ? 'none' : signature.return_type
        let control = try self.run_constant_body(signature.body, locals, depth + 1, returns)
        # A constructor initializes the existing receiver. Explicit return self
        # must still run, but callers take the initialized object from the frame.
        if constructor and control.kind in ['', 'return']:
            return Ok(ConstantValue('none'))
        let value = control.value
        if control.kind == 'return' and value is ConstantValue:
            return self.coerce_constant(returns, value, depth + 1)
        if returns == 'none' and control.kind in ['', 'return']:
            return Ok(ConstantValue('none'))
        return Err(unsupported(node))

    fn constant_object_assignment(self, node: Node, target: Node, locals: ConstantScope,
                                  depth: int64) -> Result[None, ConstantProblem]:
        if target.kind != 'ClassMemberAccess':
            return Err(unsupported(target))
        let scope = locals.owner(target.value)
        let receiver = locals.value(target.value)
        if scope is not ConstantScope:
            return Err(effectful())
        if not scope.writable:
            return Err(effectful())
        if receiver is not ConstantValue:
            return Err(unsupported(target))
        if receiver.frozen or target.children.len() != 1:
            return Err(unsupported(target))
        let field = target.children.get(0)
        if field.kind != 'ClassMemberAccess' or field.children.len() != 0:
            return Err(unsupported(field))
        let slot = self.constant_object_index(receiver, field.value)
        let layout = self.constant_class(receiver.kind)
        if slot < 0:
            return Err(unsupported(field))
        if layout is not ClassLayout:
            return Err(unsupported(field))
        for name in layout.order:
            let owner = self.constant_class(name)
            if owner is ClassLayout:
                for candidate, member in owner.fields:
                    if candidate != field.value:
                        continue
                    let current = receiver.items.get(slot)
                    if member.constant and current.kind != '@uninitialized':
                        return Err(effectful())
                    let value = try self.evaluate(node.children.get(1), locals, depth + 1, member.kind)
                    let operator = node.token.kind
                    let changed = operator in ['=', ':='] ? value :
                                  try constant_binary(operator.slice(0, operator.len() - 1), current, value)
                    receiver.items.set(slot, try self.coerce_constant(member.kind, changed, depth + 1))
                    return Ok(None)
        return Err(unsupported(field))
