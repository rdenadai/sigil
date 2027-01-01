    fn c_callback(self, node: Node, kind: string, annotation: Annotation) -> Result[Operand, CodegenError]:
        let parts = c_callback_parts(kind)
        if parts.len() == 0:
            return Err(unsupported(node))
        if annotation.reference_module == '@ffi-callback-lambda':
            let parameters = node.children.get(0).children
            let body = node.children.get(2).children.get(0)
            let excluded: set[string] = {}
            for parameter in parameters:
                excluded.add(parameter.value)
            let captures: set[string] = {}
            self.collect_lambda_captures(body, excluded, captures)
            if captures.len() != 0 or parts.len() != parameters.len() + 1:
                return Err(unsupported(node))
            let context = self.substitutions.keys()
            context.sort()
            let bindings: list[string] = []
            for parameter in context:
                bindings.append(self.substitutions.get(parameter, ''))
            let key = encoding.hex(encoding.utf8(`{kind}:{','.join(bindings)}`))
            let name = `.sigil.c.lambda{self.source_label}.{node.token.line}.{node.token.column}.{key}`
            if self.native_declarations.get(name) is None:
                try self.define_lambda(name, parameters, body, parts, '', [], [], c_abi=true)
            return Ok(Operand { kind: kind, value: `@{name}` })
        let scope = annotation.variant
        let target = self.signatures.get(qualified(scope, annotation.reference_name))
        if target is not Signature or target.blocking or user_effects(target):
            return Err(unsupported(node))
        # An extern import already uses the C ABI. It has no Sigil body
        # for a thunk to call, and its link name may differ from its alias.
        if target.c_import_name != '':
            return Ok(Operand { kind: kind, value: `@{target.c_import_name}` })
        let name = `.sigil.c.callback.{encoding.hex(encoding.utf8(qualified(scope, target.name)))}`
        if self.native_declarations.get(name) is None:
            let returns = target.return_type
            let incoming: list[string] = []
            let outgoing: list[string] = []
            if target.measure_group != '':
                outgoing.append('i64 -1')
            for index in 0..target.parameter_types.len():
                let parameter_type = target.parameter_types.get(index)
                incoming.append(`{c_parameter_type(parameter_type)} %arg{index}`)
                outgoing.append(`{self.layouts.payload_type(parameter_type)} %arg{index}`)
            let payload_type = self.layouts.llvm_type(returns)
            let call = `call {payload_type} {symbol(scope, target.name)}({', '.join(outgoing)})`
            let lines = [`define internal {c_return_type(returns)} @{name}({', '.join(incoming)}) \{`, 'entry:']
            if returns == 'none':
                lines.append(`    {call}`)
                lines.append('    ret void')
            else:
                lines.append(`    %result = {call}`)
                lines.append(`    ret {payload_type} %result`)
            lines.append('}')
            self.native_declarations.set(name, '\n'.join(lines))
        return Ok(Operand { kind: kind, value: `@{name}` })
