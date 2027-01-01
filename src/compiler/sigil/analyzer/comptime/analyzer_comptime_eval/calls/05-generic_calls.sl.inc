    fn bound_annotation(self, node: Node, scope: ConstantScope) -> string:
        let names: list[string] = []
        for binding in scope.types.keys():
            names.append(binding.slice(1, binding.len()))
        return match self.records.annotation(node, names):
            Ok(template) => self.records.substitute(template, scope.types)
            Err(_) => ''

    fn evaluate_signature(self, node: Node, signature: Signature, caller: ConstantScope,
                          depth: int64, defining_module: string,
                          fixed: map[string, string] = {}, trace: bool = true, captured: Option[ConstantScope] = None) -> Result[ConstantValue, ConstantProblem]:
        if signature.proof_only:
            return Ok(ConstantValue('none'))
        if signature.c_import_name != '':
            return Err(ConstantProblem { message: `comptime cannot call '{signature.name}', because the compiler does not have the C function` })
        if signature.native_intrinsic in ['sigil_entropy_seed', 'sigil_entropy_uuid', 'sigil_clock_monotonic', 'sigil_clock_system']:
            return Err(effectful())
        if signature.asynchronous or signature.blocking or not self.effects_handled(signature.effects) or signature.generator_element != '':
            return Err(effectful())
        let target = self.call_layouts(defining_module)
        let types = fixed.clone()
        let args = node.children
        let count = args.len()
        if count > 0:
            let last = args.get(count - 1)
            if last.kind == 'TypeArguments':
                try self.constant_type_arguments(last, signature, caller, types, target)
                count -= 1
            else if node.kind == 'IndexedCall' and last.kind == 'IndexExpression' and last.children.len() == 2:
                let written = last.children.get(1)
                if signature.generics.names.len() != 1 or written.kind != 'Identifier':
                    return Err(unsupported(node))
                let annotation = Node('TypeAnnotation', written.value, written.token, [])
                try self.constant_type_arguments(Node('TypeArguments', '', written.token, [annotation]),
                                                 signature, caller, types, target)
                count -= 1
        if count > signature.parameters.len():
            return Err(unsupported(node))
        let locals = ConstantScope({}, captured ?? self.comptime_globals(defining_module))
        let supplied: map[int64, ConstantValue] = {}
        let named_seen = false
        for index in 0..count:
            let argument = args.get(index)
            let named = argument.kind == 'NamedArgument'
            if argument.kind == 'SpreadExpression' or (named_seen and not named):
                return Err(unsupported(argument))
            named_seen := named_seen or named
            let parameter = named ? signature.parameter_index(argument.value) : index
            if parameter < 0 or parameter in supplied:
                return Err(unsupported(argument))
            let expression = named ? argument.children.get(0) : argument
            let template = signature.parameter_types.get(parameter)
            self.records.import_type(template, target)
            let concrete = self.records.substitute(template, types)
            let value = try self.evaluate(expression, caller, depth + 1, concrete.contains('$') ? '' : concrete)
            self.import_constant_type(value.kind, target)
            let inferred: map[string, string] = {}
            if target.infer(template, value.kind, types, inferred) != '':
                return Err(unsupported(argument))
            for name, kind in inferred:
                types.set(name, kind)
            supplied.set(parameter, value)
        for name in signature.generics.names:
            if types.get(`${name}`) is None:
                return Err(unsupported(node))
        locals.types := types
        let result_kind = target.substitute(signature.return_type, types)
        let arguments = self.bind_constant_parameters(signature, supplied, locals, target, defining_module, depth)
        let failure: Option[ConstantProblem] = match arguments:
            Ok(_) => None
            Err(problem) => problem
        if failure is ConstantProblem:
            self.records.import_type(result_kind, target)
            let returned = try self.catch_constant_return(failure, result_kind, depth)
            let value = returned.value
            return value is ConstantValue ? Ok(value) : Err(failure)
        let values = try arguments
        if signature.native_intrinsic in ['sigil_linalg_determinant', 'sigil_linalg_norm']:
            return self.matrix_scalar(values.get(0), signature.native_intrinsic)
        if defining_module == 'std.numbers.math' and signature.native_intrinsic != '' and result_kind == 'float64':
            return self.scalar_math(node, signature.name, values)
        if signature.native_intrinsic in ['sigil_encoding_float_bits', 'sigil_encoding_float_of']:
            let size = values.get(1).number
            if size not in [4, 8]:
                return Err(constant_failure('invalid floating point width'))
            let input = values.get(0)
            if signature.native_intrinsic == 'sigil_encoding_float_bits':
                let writer = Writer()
                writer.float(input.real, size)
                let bits: int64 = 0
                for part in writer.to_bytes():
                    bits := (bits << 8) | int64(part)
                return Ok(ConstantValue('int64', bits))
            let bytes: list[byte] = []
            for index in 0..size:
                bytes.append(byte((input.number >> (8 * (size - index - 1))) & 255))
            return match Reader(bytes).float(size):
                Ok(value) => floating_value('float64', value)
                Err(issue) => Err(constant_failure(issue.message))
        if signature.native_intrinsic in ['sigil_encoding_part', 'sigil_encoding_append_bytes']:
            let append = signature.native_intrinsic == 'sigil_encoding_append_bytes'
            let offset: int64 = append ? 1 : 0
            let source = values.get(offset)
            let start = values.get(offset + 1).number
            let length = values.get(offset + 2).number
            if append:
                let destination = values.get(0)
                if destination.frozen:
                    return Err(effectful())
                if start < 0 or length < start or length > source.items.len():
                    return Err(constant_failure('invalid byte range'))
                for index in start..length:
                    destination.items.append(source.items.get(index))
                destination.revision += 1
                return Ok(ConstantValue('none'))
            if start < 0 or length < 0 or start > source.items.len() - length:
                return Err(constant_failure('invalid byte range'))
            let items: list[ConstantValue] = []
            for index in start..(start + length):
                items.append(source.items.get(index))
            return Ok(ConstantValue(source.kind, items=items))
        if signature.pure and signature.native_intrinsic in ['sigil_digest_of', 'sigil_digest_hmac_sha256',
                                                           'sigil_digest_same', 'sigil_digest_crc32']:
            return self.constant_digest(signature.native_intrinsic, values)
        if signature.native_intrinsic == 'sigil_matrix_nest':
            let source = values.get(1)
            let vector = target.arguments(result_kind).get(0)
            if (target.base(source.kind) not in ['list', 'array'] or target.arguments(source.kind).get(0) != 'float64' or
                target.arguments(vector).get(0) != 'float64'):
                return Err(unsupported(node))
            self.records.import_type(result_kind, target)
            let elements: list[ConstantValue] = []
            for item in source.items:
                elements.append(item)
            let matrix = ConstantValue(vector, items=elements, variant='vector')
            return Ok(ConstantValue(result_kind, items=[matrix], variant='Ok'))
        if signature.native_intrinsic == 'sigil_enum_variant_at':
            self.records.import_type(result_kind, target)
            return self.constant_enum_variant_at(node, result_kind, values.get(0).number)
        if signature.native_intrinsic == 'sigil_string_decode_part' and defining_module == 'std.formats.csv':
            return self.constant_utf8_part(values.get(0), values.get(1).number, values.get(2).number)
        if defining_module == 'std.formats.regex' and signature.pure:
            if signature.native_intrinsic == 'sigil_regex_compile':
                return self.constant_regex_compile(values.get(0), result_kind)
            if signature.native_intrinsic == 'sigil_regex_parse':
                self.records.import_type(result_kind, target)
                return self.constant_regex_parse(values.get(0), result_kind)
            if signature.native_intrinsic == 'sigil_regex_match':
                return self.constant_regex_match(node, values.get(0), values.get(1))
        let execution = try self.constant_call_body(signature, locals, depth, result_kind, defining_module, trace)
        let result = execution.value
        if execution.kind == 'return' and result is ConstantValue:
            self.records.import_type(result_kind, target)
            self.records.import_type(result.kind, target)
            return self.coerce_constant(result_kind, result, depth + 1)
        if result_kind == 'none' and execution.kind == '':
            return Ok(ConstantValue('none'))
        return Err(ConstantProblem { code: 'E0407', message: `cannot embed the result of '{signature.name}' in this comptime expression` })

    fn bind_constant_parameters(self, signature: Signature, supplied: map[int64, ConstantValue], locals: ConstantScope,
                                target: RecordLayouts, defining_module: string, depth: int64) -> Result[list[ConstantValue], ConstantProblem]:
        let values: list[ConstantValue] = []
        for index in 0..signature.parameters.len():
            let parameter = signature.parameters.get(index)
            let kind = target.substitute(signature.parameter_types.get(index), locals.types)
            self.records.import_type(kind, target)
            let given = supplied.get(index)
            if given is None and parameter.children.len() < 2:
                return Err(unsupported(parameter))
            let value = (given is ConstantValue ? try self.coerce_constant(kind, given, depth + 1) :
                         try self.constant_default_value(parameter.children.get(1), kind, defining_module, locals, depth + 1))
            locals.values.set(parameter.value, value)
            values.append(value)
        return Ok(values)

    fn constant_enum_variant_at(self, node: Node, kind: string, place: int64) -> Result[ConstantValue, ConstantProblem]:
        let element = self.records.arguments(kind).get(0)
        let enumeration = self.records.fieldless_enum(element)
        if enumeration is not EnumLayout:
            return Err(unsupported(node))
        let index: int64 = 0
        for variant in enumeration.variants:
            if self.records.variant_viable(enumeration, variant, element):
                if index == place:
                    return Ok(ConstantValue(kind, items=[ConstantValue(element, variant=variant)]))
                index += 1
        return Ok(ConstantValue(kind))

    fn constant_type_arguments(self, written: Node, signature: Signature, caller: ConstantScope,
                               types: map[string, string], target: RecordLayouts) -> Result[None, ConstantProblem]:
        let names = signature.generics.names
        if written.children.len() > names.len():
            return Err(unsupported(written))
        for index in 0..written.children.len():
            let argument = written.children.get(index)
            let named = argument.kind == 'TypeNamedArgument'
            let name = named ? argument.value : names.get(index)
            if not names.contains(name) or types.contains(name):
                return Err(unsupported(argument))
            let kind = self.bound_annotation(named ? argument.children.get(0) : argument, caller)
            if kind == '' or kind.contains('$'):
                return Err(unsupported(argument))
            self.import_constant_type(kind, target)
            types.set(`${name}`, kind)
        return Ok(None)

    fn import_constant_type(self, kind: string, target: RecordLayouts) -> None:
        target.import_type(kind, self.records)
        let layout = self.constant_class(self.records.base(kind))
        if layout is ClassLayout:
            target.class_layouts.set(layout.name, layout)
            target.class_generics.set(layout.name, layout.generics)

    fn bound_receiver(self, node: Node, locals: ConstantScope) -> string:
        if node.kind == 'ReceiverMember' and node.children.len() == 2:
            let receiver = node.children.get(0)
            let member = node.children.get(1)
            if receiver.kind != 'IndexExpression' or receiver.children.len() != 2 or member.kind != 'CallExpression':
                return ''
            let name = receiver.children.get(0)
            let index = receiver.children.get(1)
            if name.kind != 'Identifier' or locals.owner(name.value) is ConstantScope or index.kind != 'Identifier':
                return ''
            let argument = Node('TypeAnnotation', index.value, index.token, [])
            return self.bound_annotation(Node('TypeAnnotation', name.value, name.token, [argument]), locals)
        if node.kind != 'ClassMemberAccess' or node.children.len() == 0:
            return ''
        if locals.owner(node.value) is ConstantScope:
            return ''
        let member = node.children.get(0)
        if member.kind != 'CallExpression':
            return ''
        if self.records.has_primitive_static(node.value):
            return node.value
        let arguments = node.children.len() == 2 and node.children.get(1).kind == 'TypeArguments' ?
            node.children.get(1).children : []
        return self.bound_annotation(Node('TypeAnnotation', node.value, node.token, arguments), locals)

    fn static_constant_call(self, node: Node, locals: ConstantScope, depth: int64,
                            kind: string) -> Result[ConstantValue, ConstantProblem]:
        let member = node.children.get(node.kind == 'ReceiverMember' ? 1 : 0)
        if member.children.len() == 0 and self.records.has_primitive_static(kind):
            if member.value == 'default':
                return Ok(ConstantValue(kind))
            if member.value in ['lowest', 'highest']:
                let high = member.value == 'highest'
                if kind in ['float32', 'float64']:
                    return Ok(ConstantValue(kind, real=high ? float64.highest() : float64.lowest()))
                if kind == 'int64':
                    return Ok(ConstantValue(kind, high ? int64.highest() : int64.lowest()))
                if kind in ['int8', 'int32', 'byte', 'char']:
                    let limit: int64 = match kind:
                        'int8' => high ? 127 : -128
                        'int32' => high ? 2147483647 : -2147483648
                        'byte' => high ? 255 : 0
                        _ => high ? 1114111 : 0
                    return Ok(ConstantValue(kind, limit))
        let object_layout = self.constant_class(self.records.base(kind))
        if object_layout is ClassLayout:
            let method = object_layout.methods.get(member.value)
            if method is ClassMethod:
                if method.is_static and not method.is_abstract and method.derived == '':
                    return self.evaluate_signature(member, method.signature, locals, depth, object_layout.module_name,
                                                   self.records.class_bindings(kind), trace=false)
        let layout = self.records.get(kind)
        if layout is RecordLayout:
            let signature = layout.static_methods.get(member.value)
            if signature is Signature:
                return self.evaluate_signature(member, signature, locals, depth, signature.module_name,
                                               self.records.bindings(layout, kind), trace=false)
        if member.value == 'from_json':
            let reader = self.records.builtin_json_reader(kind)
            let signature = self.constant_module_function(reader, JSON_MODULE)
            if signature is Signature:
                let fixed: map[string, string] = {}
                if signature.generics.names.len() != 0:
                    let args = self.records.arguments(kind)
                    let element = reader == 'enum_from_json' ? kind : args.get(reader == 'map_from_json' ? 1 : 0)
                    fixed.set('$T', element)
                return self.evaluate_signature(member, signature, locals, depth, JSON_MODULE, fixed, trace=false)
        return Err(unsupported(member))
