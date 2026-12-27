    fn bound_annotation(self, node: Node, scope: ConstantScope) -> string:
        let names: list[string] = []
        for binding in scope.types.keys():
            names.append(binding.slice(1, binding.len()))
        return match self.records.annotation(node, names):
            Ok(template) => self.records.substitute(template, scope.types)
            Err(_) => ''

    fn evaluate_signature(self, node: Node, signature: Signature, caller: ConstantScope,
                          depth: int64, defining_module: string,
                          fixed: map[string, string] = {}) -> Result[ConstantValue, ConstantProblem]:
        if signature.c_import_name != '':
            return Err(ConstantProblem { message: `comptime cannot call '{signature.name}', because the compiler does not have the C function` })
        if signature.asynchronous or signature.blocking or signature.effects.len() != 0 or signature.generator_element != '':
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
        if count != signature.parameters.len():
            return Err(unsupported(node))
        let locals = ConstantScope({}, self.comptime_globals(defining_module))
        let values: list[ConstantValue] = []
        for index in 0..count:
            let argument = args.get(index)
            if argument.kind in ['NamedArgument', 'SpreadExpression']:
                return Err(unsupported(argument))
            let template = signature.parameter_types.get(index)
            self.records.import_type(template, target)
            let concrete = self.records.substitute(template, types)
            let value = try self.evaluate(argument, caller, depth + 1, concrete.contains('$') ? '' : concrete)
            target.import_type(value.kind, self.records)
            let inferred: map[string, string] = {}
            if target.infer(template, value.kind, types, inferred) != '':
                return Err(unsupported(argument))
            for name, kind in inferred:
                types.set(name, kind)
            values.append(value)
        for name in signature.generics.names:
            if types.get(`${name}`) is None:
                return Err(unsupported(node))
        locals.types := types
        for index in 0..count:
            let concrete = target.substitute(signature.parameter_types.get(index), types)
            self.records.import_type(concrete, target)
            locals.values.set(signature.parameters.get(index).value, try constant_cast(concrete, values.get(index)))
        let result_kind = target.substitute(signature.return_type, types)
        let execution = try self.constant_call_body(signature, locals, depth, result_kind, defining_module)
        let result = execution.value
        if execution.kind == 'return' and result is ConstantValue:
            self.records.import_type(result_kind, target)
            self.records.import_type(result.kind, target)
            return constant_cast(result_kind, result)
        if result_kind == 'none' and execution.kind == '':
            return Ok(ConstantValue('none'))
        return Err(ConstantProblem { code: 'E0407', message: `cannot embed the result of '{signature.name}' in this comptime expression` })

    fn constant_type_arguments(self, written: Node, signature: Signature, caller: ConstantScope,
                               types: map[string, string], target: RecordLayouts) -> Result[None, ConstantProblem]:
        let names = signature.generics.names
        if written.children.len() > names.len():
            return Err(unsupported(written))
        for index in 0..written.children.len():
            let argument = written.children.get(index)
            let name = argument.kind == 'TypeNamedArgument' ?
                signature.generics.aliases.get(argument.value, argument.value) : names.get(index)
            if not names.contains(name):
                return Err(unsupported(argument))
            let annotation = argument.kind == 'TypeNamedArgument' ? argument.children.get(0) : argument
            let kind = self.bound_annotation(annotation, caller)
            if kind == '' or kind.contains('$'):
                return Err(unsupported(argument))
            target.import_type(kind, self.records)
            types.set(`${name}`, kind)
        return Ok(None)

    fn bound_receiver(self, node: Node, locals: ConstantScope) -> string:
        if node.kind != 'ClassMemberAccess' or node.children.len() == 0:
            return ''
        if locals.owner(node.value) is ConstantScope:
            return ''
        let member = node.children.get(0)
        if member.kind != 'CallExpression':
            return ''
        let arguments = node.children.len() == 2 and node.children.get(1).kind == 'TypeArguments' ?
            node.children.get(1).children : []
        return self.bound_annotation(Node('TypeAnnotation', node.value, node.token, arguments), locals)

    fn static_constant_call(self, node: Node, locals: ConstantScope, depth: int64,
                            kind: string) -> Result[ConstantValue, ConstantProblem]:
        let member = node.children.get(0)
        let layout = self.records.get(kind)
        if layout is RecordLayout:
            let signature = layout.static_methods.get(member.value)
            if signature is Signature:
                return self.evaluate_signature(member, signature, locals, depth, signature.module_name,
                                               self.records.bindings(layout, kind))
        if member.value == 'from_json':
            let reader = self.records.builtin_json_reader(kind)
            let signature = self.constant_module_function(reader, JSON_MODULE)
            if signature is Signature:
                let fixed: map[string, string] = {}
                if signature.generics.names.len() != 0:
                    let args = self.records.arguments(kind)
                    let element = reader == 'enum_from_json' ? kind : args.get(reader == 'map_from_json' ? 1 : 0)
                    fixed.set('$T', element)
                return self.evaluate_signature(member, signature, locals, depth, JSON_MODULE, fixed)
        return Err(unsupported(member))
