    fn string_literal(self, node: Node, hint: string) -> Result[ConstantValue, ConstantProblem]:
        let text = decode_source_text(node.value)
        return match text:
            Ok(value) => self.decoded_text(node, hint, value)
            Err(problem) => Err(ConstantProblem { message: problem.message })

    fn decoded_text(self, node: Node, hint: string, value: string) -> Result[ConstantValue, ConstantProblem]:
        if node.kind == 'CharLiteral' or hint == 'char':
            if value.len() != 1:
                return Err(constant_failure('char literal must decode to one character'))
            return Ok(ConstantValue('char', int64(char(value))))
        return Ok(string_value(value))

    fn string_template(self, node: Node, locals: ConstantScope, depth: int64) -> Result[ConstantValue, ConstantProblem]:
        let pieces: list[string] = []
        let count: int64 = 0
        for child in node.children:
            let value = try self.evaluate(child, locals, depth)
            let display_layout = self.constant_class(value.kind)
            let shown = value
            if display_layout is ClassLayout and display_layout.methods.get('to_string') is ClassMethod:
                let member = Node('CallExpression', 'to_string', child.token, [])
                let owner = child.kind == 'Identifier' ? locals.owner(child.value) : None
                let writable = owner is ConstantScope ? owner.writable : not value.frozen
                shown := try self.member_call(value, member, locals, depth + 1, writable)
            let text = try constant_text(shown)
            count += text.len()
            if count > 1048576:
                return Err(ConstantProblem { code: 'E0409', message: 'the value is larger than 1 MiB' })
            pieces.append(text)
        return Ok(string_value(''.join(pieces)))

    fn collection_hint(self, kind: string, family: string) -> string:
        let shape = self.records.base(kind)
        if shape == family:
            return kind
        if shape == 'Option':
            return self.collection_hint(self.records.arguments(kind).get(0), family)
        if shape != 'Union':
            return ''
        let selected = ''
        for member in self.records.arguments(kind):
            let hint = self.collection_hint(member, family)
            if hint != '':
                if selected != '':
                    return ''
                selected := hint
        return selected

    fn sequence_literal(self, node: Node, locals: ConstantScope, depth: int64, hint: string) -> Result[ConstantValue, ConstantProblem]:
        let family = match node.kind:
            'ListLiteral' => 'list'
            'ArrayLiteral' => 'array'
            _ => self.records.base(hint) == 'tuple...' ? 'tuple...' : 'tuple'
        let known = self.records.arguments(self.collection_hint(hint, family))
        let items: list[ConstantValue] = []
        let item_types: list[string] = []
        let element = family != 'tuple' and known.len() > 0 ? known.get(0) : ''
        for index in 0..node.children.len():
            let child = node.children.get(index)
            let wanted = (family == 'tuple' and index < known.len() ? known.get(index) : element)
            if child.kind == 'SpreadExpression' and family in ['list', 'array']:
                let spread = try self.evaluate(child.children.get(0), locals, depth, '')
                if self.records.base(spread.kind) not in ['list', 'array', 'tuple']:
                    return Err(unsupported(child))
                for source in spread.items:
                    let entry = element == '' ? source : try self.coerce_constant(element, source, depth)
                    items.append(try self.collection_value(entry, depth))
                    if element == '':
                        element := source.kind
                continue
            let value = try self.evaluate(child, locals, depth, wanted)
            let item = wanted == '' ? value : try self.coerce_constant(wanted, value, depth)
            items.append(try self.collection_value(item, depth))
            # A proven refinement stores its scalar payload. Keep the declared
            # element type for the whole aggregate and every subsequent item.
            item_types.append(wanted == '' ? item.kind : wanted)
            if family != 'tuple' and element == '':
                element := item.kind
        if family != 'tuple' and element == '':
            return Err(unsupported(node))
        let parts = (family == 'tuple' ? item_types :
                     family == 'array' ? [element, items.len().to_string()] : [element])
        let kind = self.records.apply_type(family, parts)
        return Ok(ConstantValue(kind, items=items))

    fn sequence_item(self, node: Node, locals: ConstantScope, depth: int64) -> Result[ConstantValue, ConstantProblem]:
        let value = try self.evaluate(node.children.get(0), locals, depth)
        let number = try self.evaluate(node.children.get(1), locals, depth)
        let position = number.number
        if value.kind == 'string':
            if position < 0 or position >= value.text.len():
                return Err(constant_failure('string index is out of bounds'))
            let character = char(value.text.slice(position, position + 1))
            return Ok(ConstantValue('char', int64(character)))
        if self.records.junction(value.kind):
            if position < 0 or position >= value.items.len():
                return Err(constant_failure(`Runtime error: junction index {position} out of range for length {value.items.len()}`))
            return Ok(self.constant_junction(self.records.base(value.kind), [value.items.get(position)], value.kind))
        if self.records.base(value.kind) not in ['list', 'array', 'tuple', 'tuple...']:
            return Err(unsupported(node))
        if position < 0 or position >= value.items.len():
            return Err(constant_failure('collection index is out of bounds'))
        return Ok(value.items.get(position))

    fn hashed_literal(self, node: Node, locals: ConstantScope, depth: int64, hint: string) -> Result[ConstantValue, ConstantProblem]:
        let mapping = node.kind == 'MapLiteral' or node.children.len() == 0 and self.collection_hint(hint, 'map') != ''
        let family = mapping ? 'map' : 'set'
        let known = self.records.arguments(self.collection_hint(hint, family))
        let key_kind = known.len() > 0 ? known.get(0) : ''
        let item_kind = known.len() > 1 ? known.get(1) : ''
        let items: list[ConstantValue] = []
        for child in node.children:
            let key = try self.evaluate(mapping ? child.children.get(0) : child, locals, depth, key_kind)
            if key_kind == '':
                key_kind := key.kind
            let needle = try self.coerce_constant(key_kind, key, depth)
            let index = try self.hashed_index(items, needle, mapping)
            if mapping:
                let value = try self.evaluate(child.children.get(1), locals, depth, item_kind)
                if item_kind == '':
                    item_kind := value.kind
                let stored = try self.coerce_constant(item_kind, value, depth)
                self.map_store(items, index, needle, try self.collection_value(stored, depth))
            else if index < 0:
                items.append(needle)
        if key_kind == '' or mapping and item_kind == '':
            return Err(unsupported(node))
        let kind = self.records.apply_type(family, mapping ? [key_kind, item_kind] : [key_kind])
        return Ok(ConstantValue(kind, items=items))

    fn constant_equal(self, a: ConstantValue, b: ConstantValue, depth: int64) -> Result[bool, ConstantProblem]:
        self.steps += 1
        if self.exhausted(depth):
            return Err(step_limit())
        let family = self.records.base(a.kind)
        if (self.records.enum_type(a.kind) is EnumLayout or self.records.get(a.kind) is RecordLayout or
            family in ['tuple', 'Option', 'Result', 'Union']):
            if a.kind != b.kind or a.variant != b.variant or a.items.len() != b.items.len():
                return Ok(false)
            for index in 0..a.items.len():
                if not (try self.constant_equal(a.items.get(index), b.items.get(index), depth + 1)):
                    return Ok(false)
            return Ok(true)
        return Ok((try constant_binary('==', a, b)).number != 0)

    fn hashed_index(self, items: list[ConstantValue], needle: ConstantValue, mapping: bool) -> Result[int64, ConstantProblem]:
        let stride: int64 = mapping ? 2 : 1
        for position in range(0, items.len(), stride):
            if try self.constant_equal(items.get(position), needle, 0):
                return Ok(position)
        return Ok(-1)

    fn map_store(self, items: list[ConstantValue], index: int64, key: ConstantValue, value: ConstantValue) -> None:
        if index < 0:
            items.append(key)
            items.append(value)
        else:
            items.set(index + 1, value)

    fn hashed_method(self, receiver: ConstantValue, member: Node, locals: ConstantScope, depth: int64,
                     mapping: bool, writable: bool) -> Result[ConstantValue, ConstantProblem]:
        let name = member.value
        let count = member.children.len()
        if mapping and count == 0 and name in ['keys', 'values']:
            let offset: int64 = name == 'keys' ? 0 : 1
            let items: list[ConstantValue] = []
            for index in range(offset, receiver.items.len(), 2):
                items.append(receiver.items.get(index))
            let kind = self.records.arguments(receiver.kind).get(offset)
            return Ok(ConstantValue(self.records.apply_type('list', [kind]), items=items))
        if count < 1 or count > 2:
            return Err(unsupported(member))
        let types = self.records.arguments(receiver.kind)
        let key_kind = types.get(0)
        let key = try self.coerce_constant(key_kind, try self.evaluate(member.children.get(0), locals, depth, key_kind), depth)
        let items = receiver.items
        let index = try self.hashed_index(items, key, mapping)
        if name == 'contains' and count == 1:
            return Ok(boolean_value(index >= 0))
        if name in ['set', 'add', 'remove'] and not writable:
            return Err(effectful())
        if name in ['set', 'add', 'remove'] and receiver.frozen:
            return Err(constant_failure('cannot change a frozen collection'))
        if not mapping:
            if name == 'add' and count == 1:
                if index < 0:
                    items.append(key)
                    receiver.revision += 1
                return Ok(boolean_value(index < 0))
            if name == 'remove' and count == 1:
                if index >= 0:
                    let _ = items.remove(index)
                    receiver.revision += 1
                return Ok(boolean_value(index >= 0))
            return Err(unsupported(member))
        let item_kind = types.get(1)
        let fallback = count == 2 ? try self.evaluate(member.children.get(1), locals, depth, item_kind) : ConstantValue('none')
        if name == 'set' and count == 2:
            let converted = try self.coerce_constant(item_kind, fallback, depth)
            self.map_store(items, index, key, try self.collection_value(converted, depth))
            receiver.revision += 1
            return Ok(ConstantValue('none'))
        if name == 'get':
            let found = index >= 0 ? items.get(index + 1) : fallback
            let result = count == 2 or self.records.base(item_kind) == 'Option' ? item_kind : self.records.apply_type('Option', [item_kind])
            return self.coerce_constant(result, found, depth)
        return Err(unsupported(member))

    fn record_literal(self, node: Node, locals: ConstantScope, depth: int64, hint: string) -> Result[ConstantValue, ConstantProblem]:
        let layout = self.records.get(node.value)
        if layout is not RecordLayout:
            return Err(unsupported(node))
        let enumeration = self.records.owner_of_variant(layout.name)
        let result = enumeration is EnumLayout ? enumeration.name : layout.name
        let contextual = self.records.base(hint) == result ? hint : result
        let names = layout.source_name.split('.')
        let variant = enumeration is EnumLayout ? names.get(names.len() - 1) : ''
        # A variant returning E[list[T]] stores T, not the entire list.
        let count = node.children.len()
        let arguments = self.records.arguments(contextual)
        if count > 0 and node.children.get(count - 1).kind == 'TypeArguments':
            count -= 1
            arguments := []
            for annotation in node.children.get(count).children:
                let kind = self.bound_annotation(annotation, locals)
                if kind == '':
                    return Err(unsupported(annotation))
                arguments.append(kind)
            contextual := self.records.apply_type(result, arguments)
        if enumeration is EnumLayout and arguments.len() > 0:
            let matched = self.records.variant_arguments(enumeration, variant, contextual)
            if matched is None:
                return Err(unsupported(node))
            arguments := matched ?? []
        let generic = layout.generics.names.len() > 0
        let bindings: map[string, string] = {}
        if generic and arguments.len() == layout.generics.names.len():
            bindings := self.records.bindings(layout, self.records.apply_type(layout.name, arguments), true)
        let values: map[string, ConstantValue] = {}
        for position in 0..count:
            let argument = node.children.get(position)
            if argument.kind == 'SpreadExpression':
                let value = try self.evaluate(argument.children.get(0), locals, depth, contextual)
                if generic and self.records.base(value.kind) == layout.name:
                    for name, part in self.records.bindings(layout, value.kind):
                        if not bindings.contains(name):
                            bindings.set(name, part)
                for index in 0..value.fields.len():
                    values.set(value.fields.get(index), value.items.get(index))
                continue
            if argument.kind != 'NamedArgument':
                return Err(unsupported(argument))
            let field = layout.field(argument.value)
            if field is not RecordField:
                return Err(unsupported(argument))
            let kind = self.records.substitute(field.kind, bindings)
            let source = try self.evaluate(argument.children.get(0), locals, depth, kind.contains('$') ? '' : kind)
            if generic and kind.contains('$'):
                let inferred: map[string, string] = {}
                if self.records.infer(field.kind, source.kind, bindings, inferred) != '':
                    return Err(unsupported(argument))
                for name, part in inferred:
                    bindings.set(name, part)
                kind := self.records.substitute(field.kind, bindings)
            values.set(field.name, try self.snapshot(try self.coerce_constant(kind, source, depth), depth))
        if generic:
            let concrete: list[string] = []
            for name in layout.generics.names:
                concrete.append(bindings.get(`${name}`, 'Unknown'))
            contextual := enumeration is EnumLayout ? self.records.variant_result(enumeration, variant, concrete) :
                          self.records.apply_type(layout.name, concrete)
            if contextual.contains('Unknown'):
                return Err(unsupported(node))
        let fields: list[string] = []
        let items: list[ConstantValue] = []
        for field in layout.fields:
            let value = values.get(field.name)
            fields.append(field.name)
            if value is ConstantValue:
                items.append(value)
            else:
                let initializer = layout.defaults.get(field.name)
                if initializer is not Node:
                    return Err(ConstantProblem { message: `comptime requires a value for '{field.name}'` })
                let kind = self.records.substitute(field.kind, bindings)
                let source = try self.evaluate(initializer, locals, depth + 1, kind)
                items.append(try self.snapshot(try self.coerce_constant(kind, source, depth), depth))
        if layout.invariants.len() > 0:
            let scope = ConstantScope({}, self.comptime_globals(self.comptime_module), writable=false)
            scope.types := bindings
            for index in 0..fields.len():
                scope.values.set(fields.get(index), items.get(index))
            for clause in layout.invariants:
                try self.constant_condition(clause, scope, depth + 1, 'invariant')
        return Ok(ConstantValue(contextual, items=items, fields=fields, variant=variant))

    fn collection_value(self, value: ConstantValue, depth: int64) -> Result[ConstantValue, ConstantProblem]:
        # Json boxes its lists and maps by reference, which TOML uses to build nested tables.
        return value.kind == JSON_TYPE ? Ok(value) : self.snapshot(value, depth)

    pub fn snapshot(self, value: ConstantValue, depth: int64) -> Result[ConstantValue, ConstantProblem]:
        let family = self.records.base(value.kind)
        if value.frozen or family not in ['list', 'array', 'map', 'set', 'tuple', 'Option', 'Result', 'Union']:
            return Ok(value)
        self.steps += 1 + value.items.len()
        if self.exhausted(depth):
            return Err(step_limit())
        let items: list[ConstantValue] = []
        for part in value.items:
            items.append(try self.snapshot(part, depth + 1))
        return Ok(ConstantValue(value.kind, items=items, fields=value.fields, variant=value.variant, frozen=true))

    fn module_math(self, member: Node, locals: ConstantScope, depth: int64) -> Result[ConstantValue, ConstantProblem]:
        if member.kind != 'CallExpression':
            return match member.value:
                'INFINITY' => floating_value('float64', math.INFINITY)
                'NAN' => floating_value('float64', math.NAN)
                'PI' => floating_value('float64', math.PI)
                'TAU' => floating_value('float64', math.TAU)
                'E' => floating_value('float64', math.E)
                _ => Err(unsupported(member))
        for entry in math_intrinsics():
            if entry.name != member.value or entry.parameters.len() != member.children.len():
                continue
            let args: list[ConstantValue] = []
            for parameter in entry.parameters:
                args.append(ConstantValue('float64'))
            for index in 0..member.children.len():
                let argument = member.children.get(index)
                let position = index
                if argument.kind == 'NamedArgument':
                    for slot in 0..entry.parameters.len():
                        if entry.parameters.get(slot) == argument.value:
                            position := slot
                    argument := argument.children.get(0)
                let value = try self.evaluate(argument, locals, depth, 'float64')
                args.set(position, try constant_cast('float64', value))
            return self.scalar_math(member, member.value, args)
        return Err(unsupported(member))

    fn scalar_math(self, node: Node, name: string, args: list[ConstantValue]) -> Result[ConstantValue, ConstantProblem]:
        if args.len() == 2:
            let first = args.get(0).real
            let second = args.get(1).real
            return match name:
                'pow' => floating_value('float64', math.pow(first, second))
                'hypot' => floating_value('float64', math.hypot(first, second))
                'atan2' => floating_value('float64', math.atan2(first, second))
                _ => Err(unsupported(node))
        if args.len() != 1:
            return Err(unsupported(node))
        let number = args.get(0).real
        return match name:
            'sqrt' => floating_value('float64', math.sqrt(number))
            'cbrt' => floating_value('float64', math.cbrt(number))
            'floor' => floating_value('float64', math.floor(number))
            'ceil' => floating_value('float64', math.ceil(number))
            'trunc' => floating_value('float64', math.trunc(number))
            'round' => floating_value('float64', math.round(number))
            'exp' => floating_value('float64', math.exp(number))
            'log' => floating_value('float64', math.log(number))
            'log2' => floating_value('float64', math.log2(number))
            'log10' => floating_value('float64', math.log10(number))
            'sin' => floating_value('float64', math.sin(number))
            'cos' => floating_value('float64', math.cos(number))
            'tan' => floating_value('float64', math.tan(number))
            'asin' => floating_value('float64', math.asin(number))
            'acos' => floating_value('float64', math.acos(number))
            'atan' => floating_value('float64', math.atan(number))
            _ => Err(unsupported(node))

    fn member_expression(self, node: Node, locals: ConstantScope, depth: int64, hint: string) -> Result[ConstantValue, ConstantProblem]:
        if node.kind == 'ReceiverMember' and node.children.len() == 2:
            let held = self.bound_receiver(node, locals)
            if held != '':
                return self.static_constant_call(node, locals, depth, held)
            let receiver = try self.evaluate(node.children.get(0), locals, depth)
            return self.member_call(receiver, node.children.get(1), locals, depth, true)
        if node.value == 'super' and node.children.len() == 1:
            return self.constant_super_member(node, locals, depth + 1)
        if node.children.len() != 1:
            let held = self.bound_receiver(node, locals)
            return held == '' ? Err(unsupported(node)) : self.static_constant_call(node, locals, depth, held)
        let member = node.children.get(0)
        let owner = locals.owner(node.value)
        if owner is not ConstantScope:
            let enumeration = self.records.enum_type(node.value)
            if enumeration is EnumLayout and member.kind == 'ClassMemberAccess':
                let layout = self.records.get(enumeration.records.get(member.value, ''))
                let kind = self.records.base(hint) == enumeration.name ? hint : enumeration.name
                if layout is RecordLayout and layout.fields.len() == 0 and enumeration.generics.names.len() == self.records.arguments(kind).len():
                    return Ok(ConstantValue(kind, variant=member.value))
            let imported = self.module_route(node)
            if imported is Node:
                return self.module_expression(imported, locals, depth)
            let held = self.bound_receiver(node, locals)
            if held != '':
                return self.static_constant_call(node, locals, depth, held)
            if self.comptime_module == self.comptime_home and self.math_aliases.contains(node.value):
                return self.module_math(member, locals, depth)
            if self.comptime_module == self.comptime_home and self.encoding_aliases.contains(node.value):
                return self.module_encoding(member, locals, depth)
            return Err(unknown_value(node.value))
        let value = locals.value(node.value)
        if value is not ConstantValue:
            return Err(unknown_value(node.value))
        return self.member_call(value, member, locals, depth, owner.writable)

    fn constant_safe_member(self, node: Node, locals: ConstantScope, depth: int64,
                            hint: string) -> Result[ConstantValue, ConstantProblem]:
        let source = node.children.get(0)
        let scope = source.kind == 'Identifier' ? locals.owner(source.value) : None
        # A narrowed identifier still has its original Option when used as the receiver of ?.
        let original = scope is ConstantScope ? scope.values.get(source.value) : None
        let receiver = original is ConstantValue and self.records.base(original.kind) == 'Option' ? original :
                       try self.evaluate(source, locals, depth)
        let unit = self.modules.get(self.comptime_module)
        let types = self.comptime_module != self.comptime_home and unit is ModuleExports ?
                    unit.safe_member_types : self.home_safe_member_types
        let annotated = types.get(constant_site(node), '')
        let kind = annotated != '' ? self.records.substitute(annotated, locals.types) :
                   self.records.base(hint) == 'Option' ? hint : ''
        if self.constant_absent(receiver):
            return Ok(ConstantValue(kind == '' ? self.records.apply_type('Option', ['Unknown']) : kind))
        if self.records.base(receiver.kind) != 'Option':
            return Err(unsupported(node))
        let writable = not receiver.frozen and (scope is not ConstantScope or scope.writable)
        let result = try self.member_call(receiver.items.get(0), node.children.get(1), locals, depth, writable)
        if self.records.base(result.kind) == 'Option':
            return Ok(result)
        let wrapped = kind == '' ? self.records.apply_type('Option', [result.kind]) : kind
        let payload = try self.coerce_constant(self.records.arguments(wrapped).get(0), result, depth)
        return Ok(ConstantValue(wrapped, items=[payload]))

    fn vector_median(self, vector: ConstantValue) -> Result[ConstantValue, ConstantProblem]:
        let count = vector.items.len()
        if count == 0:
            return Err(constant_failure('median of an empty matrix'))
        self.steps += count
        if self.exhausted():
            return Err(step_limit())
        let ordered: list[float64] = []
        for item in vector.items:
            ordered.append(item.real)
        ordered.sort()
        let high = ordered.get(count // 2)
        let low = ordered.get((count - 1) // 2)
        # Match the runtime's quantile interpolation, including a gap larger than float64.
        let gap = high - low
        return floating_value('float64', math.is_finite(gap) ? high - gap * 0.5 : low * 0.5 + high * 0.5)

    fn member_call(self, receiver: ConstantValue, member: Node, locals: ConstantScope, depth: int64,
                   writable: bool) -> Result[ConstantValue, ConstantProblem]:
        let object_layout = self.constant_class(receiver.kind)
        if object_layout is ClassLayout:
            return self.constant_object_member(receiver, object_layout, member, locals, depth + 1, writable)
        if member.kind == 'ClassMemberAccess' and member.children.len() <= 1:
            for index in 0..receiver.fields.len():
                if receiver.fields.get(index) == member.value:
                    let value = receiver.items.get(index)
                    if member.children.len() == 1:
                        return self.member_call(value, member.children.get(0), locals, depth + 1, writable and not receiver.frozen)
                    return Ok(value)
        if member.kind != 'CallExpression':
            return Err(unsupported(member))
        let family = self.records.base(receiver.kind)
        let count = member.children.len()
        if member.value in ['add', 'subtract', 'multiply', 'divide', 'negate'] and (integer_type(receiver.kind) or
            floating_type(receiver.kind) or self.records.record_arithmetic(receiver.kind, member.value) is Signature):
            let operator = match member.value:
                'add' => '+'
                'subtract' or 'negate' => '-'
                'multiply' => '*'
                _ => '/'
            let token = Token { ...member.token, kind: operator, value: operator }
            let operation = Node('BinaryExpression', operator, token, [])
            if member.value == 'negate' and count == 0:
                return self.constant_operator(operation, receiver, None, depth + 1)
            if count == 1 and member.value != 'negate':
                let argument = member.children.get(0)
                let value = argument.kind == 'NamedArgument' ? argument.children.get(0) : argument
                let other = try self.constant_typed_expression(value, receiver.kind, locals, depth + 1)
                return self.constant_operator(operation, receiver, other, depth + 1, receiver.kind)
        if family == 'Matrix' and count == 0:
            let shape = self.matrix_dimensions(receiver)
            if member.value == 'shape':
                let dimensions: list[ConstantValue] = []
                for axis in shape:
                    dimensions.append(ConstantValue('int64', axis))
                return Ok(ConstantValue(self.records.apply_type('list', ['int64']), items=dimensions))
            if member.value == 'rank':
                return Ok(ConstantValue('int64', shape.len()))
            if member.value == 'size':
                return Ok(ConstantValue('int64', receiver.items.len()))
            if member.value == 'median':
                return self.vector_median(receiver)
        if member.value == 'len' and count == 0:
            return Ok(ConstantValue('int64', self.length(receiver)))
        if text_scalar(receiver.kind):
            if member.value == 'to_string' and count == 0:
                return Ok(string_value(try constant_text(receiver)))
            let signature = text_method(receiver.kind, member.value, count, member.token)
            if signature is Signature:
                return self.evaluate_text_method(receiver, member, signature, locals, depth)
        if family in ['list', 'array'] and member.value in ['set', 'insert', 'get', 'remove']:
            return self.constant_indexed(receiver, member, locals, depth, writable)
        if family == 'tuple' and member.value == 'get' and count == 1:
            let index = try self.evaluate(member.children.get(0), locals, depth)
            if index.number < 0 or index.number >= receiver.items.len():
                return Err(constant_failure('collection index is out of bounds'))
            return Ok(receiver.items.get(index.number))
        if family in ['list', 'map', 'set'] and member.value == 'clear' and count == 0:
            if not writable:
                return Err(effectful())
            if receiver.frozen:
                return Err(constant_failure('cannot change a frozen collection'))
            receiver.items.clear()
            receiver.revision += 1
            return Ok(ConstantValue('none'))
        if family == 'list' and member.value == 'append' and count == 1:
            if not writable:
                return Err(effectful())
            if receiver.frozen:
                return Err(constant_failure('cannot change a frozen list'))
            let element = self.records.arguments(receiver.kind).get(0)
            let value = try self.evaluate(member.children.get(0), locals, depth, element)
            receiver.items.append(try self.collection_value(try self.coerce_constant(element, value, depth), depth))
            receiver.revision += 1
            return Ok(ConstantValue('none'))
        if family in ['list', 'array'] and member.value == 'contains' and count == 1:
            let element = self.records.arguments(receiver.kind).get(0)
            let value = try self.evaluate(member.children.get(0), locals, depth, element)
            return Ok(boolean_value(try self.constant_membership(value, receiver, depth)))
        if family in ['map', 'set']:
            return self.hashed_method(receiver, member, locals, depth, family == 'map', writable)
        return Err(unsupported(member))

    fn length(self, value: ConstantValue) -> int64:
        return (value.kind == 'string' ? value.text.len() :
            self.records.base(value.kind) == 'map' ? value.items.len() // 2 : value.items.len())

    fn string_method(self, receiver: string, member: Node, argument: ConstantValue) -> Result[ConstantValue, ConstantProblem]:
        if member.value == 'join' and self.records.base(argument.kind) in ['list', 'array', 'tuple']:
            let pieces: list[string] = []
            let count: int64 = 0
            for item in argument.items:
                if item.kind != 'string':
                    return Err(unsupported(member))
                count += item.text.len() + (pieces.len() == 0 ? 0 : receiver.len())
                if count > 1048576:
                    return Err(ConstantProblem { code: 'E0409', message: 'the value is larger than 1 MiB' })
                pieces.append(item.text)
            return Ok(string_value(receiver.join(pieces)))
        if argument.kind != 'string':
            return Err(unsupported(member))
        if member.value == 'split' and argument.text != '':
            let items: list[ConstantValue] = []
            for piece in receiver.split(argument.text):
                items.append(string_value(piece))
            return Ok(ConstantValue(self.records.apply_type('list', ['string']), items=items))
        return match member.value:
            'starts_with' => Ok(boolean_value(receiver.starts_with(argument.text)))
            'ends_with' => Ok(boolean_value(receiver.ends_with(argument.text)))
            'contains' => Ok(boolean_value(receiver.contains(argument.text)))
            _ => Err(unsupported(member))

    fn float_literal(self, node: Node, hint: string) -> Result[ConstantValue, ConstantProblem]:
        let text = node.value.replace('_', '')
        let kind = hint == 'float64' or not fitting_decimal(text, 'float32') ? 'float64' : 'float32'
        return match float64.parse(text):
            Ok(value) => floating_value(kind, value)
            Err(_) => fitting_decimal(text, 'float64') ? floating_value(kind, 0.0) :
                Err(constant_failure('float literal is out of range'))
