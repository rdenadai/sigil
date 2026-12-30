    fn constant_indexed(self, receiver: ConstantValue, member: Node, locals: ConstantScope,
                        depth: int64, writable: bool) -> Result[ConstantValue, ConstantProblem]:
        let kind = self.records.arguments(receiver.kind).get(0)
        let index: int64 = 0
        let replacement: Option[ConstantValue] = None
        for position in 0..member.children.len():
            let argument = member.children.get(position)
            let named = argument.kind == 'NamedArgument'
            let input = named ? argument.children.get(0) : argument
            if named ? argument.value == 'index' : position == 0:
                index := (try self.constant_typed_expression(input, 'int64', locals, depth)).number
            else:
                replacement := try self.constant_typed_expression(input, kind, locals, depth)
        let inside = index >= 0 and index < receiver.items.len()
        if member.value == 'get':
            if inside:
                return Ok(receiver.items.get(index))
            if replacement is ConstantValue:
                return Ok(replacement)
            return Err(constant_failure('collection index is out of bounds'))
        if not writable:
            return Err(effectful())
        if receiver.frozen:
            return Err(constant_failure('cannot change a frozen collection'))
        if not inside and not (member.value == 'insert' and index == receiver.items.len()):
            return Err(constant_failure('collection index is out of bounds'))
        if member.value == 'remove':
            receiver.revision += 1
            return Ok(receiver.items.remove(index))
        if replacement is not ConstantValue:
            return Err(unsupported(member))
        let stored = try self.collection_value(replacement, depth)
        if member.value == 'insert':
            receiver.items.insert(index, stored)
        else:
            receiver.items.set(index, stored)
        receiver.revision += 1
        return Ok(ConstantValue('none'))
