    fn json_reader_name(self, kind: string) -> string:
        let family = self.json_collection_family(kind)
        if family != '':
            return `{family}_from_json`
        if self.layouts.enum_layout(kind) is EnumLayout:
            return 'enum_from_json'
        return self.unit.analysis.records.builtin_json_reader(kind)

    fn json_collection_family(self, kind: string) -> string:
        if list_element(kind) != '':
            return 'list'
        if map_parts(kind).len() == 2 and map_parts(kind).get(0) == 'string':
            return 'map'
        if kind != JSON_TYPE and option_part(kind) != '':
            return 'option'
        return ''

    fn json_collection_element(self, kind: string) -> string:
        if list_element(kind) != '':
            return list_element(kind)
        let members = map_parts(kind)
        return members.len() == 2 ? members.get(1) : option_part(kind)

    fn lower_builtin_json_reader(self, node: Node, kind: string, name: string) -> Result[Operand, CodegenError]:
        let declared = self.signatures.get(qualified(JSON_MODULE, name))
        if declared is not Signature:
            return Err(unsupported(node))
        let codec = self.specialize_derived_function(declared, kind)
        let start = self.managed_slots.len()
        let values = try self.call_arguments(node, codec.signature, JSON_MODULE, codec.label)
        let result = self.object_invoke(codec.label, codec.signature.return_type, values)
        self.release_temporaries(start)
        return Ok(result)

    fn lower_json_encoder(self, receiver: Operand, node: Node) -> Result[Operand, CodegenError]:
        let records = self.unit.analysis.records
        if receiver.kind.starts_with('Union[') or records.accepts(JSON_TYPE, receiver.kind):
            return self.convert(receiver, JSON_TYPE, node)
        let layout = self.layouts.record_layout(receiver.kind)
        let target = ''
        let scope = JSON_MODULE
        if layout is LoweredRecord:
            target := record_static_name(layout.source_name, 'to_json')
            scope := layout.scope
        else if self.layouts.enum_layout(receiver.kind) is EnumLayout:
            target := 'enum_to_json'
        else:
            let family = self.json_collection_family(receiver.kind)
            if family == '':
                return Err(unsupported(node))
            target := `{family}_to_json`
        let declared = self.signatures.get(qualified(scope, target))
        if declared is not Signature:
            return Err(unsupported(node))
        let codec = self.specialize_derived_function(declared, receiver.kind)
        let start = self.managed_slots.len()
        let input = self.hold_argument(receiver)
        let result = self.object_invoke(codec.label, codec.signature.return_type, [input])
        self.release_temporaries(start)
        return Ok(result)

    fn specialize_derived_function(self, declared: Signature, kind: string) -> FunctionSpecialization:
        let callee = symbol(declared.module_name, declared.name)
        if declared.generics.names.len() == 0:
            return FunctionSpecialization(callee, declared, {})
        let records = self.unit.analysis.records
        let owner = self.layouts.modules.get(declared.module_name)
        if owner is CompileUnit:
            records := owner.analysis.records
        let bindings = declared.name.starts_with('.record.') ?
            self.layouts.record_specialization_types(kind, declared.generics.names) :
            {'$T': declared.name.starts_with('enum_') ? kind : self.json_collection_element(kind)}
        let concrete: list[string] = []
        for name in declared.generics.names:
            concrete.append(bindings.get(`${name}`, ''))
        let parameters: list[string] = []
        for parameter in declared.parameter_types:
            parameters.append(records.substitute(parameter, bindings))
        let returns = records.substitute(declared.return_type, bindings)
        let signature = Signature(declared.name, declared.token, declared.parameters, parameters,
                                  returns, declared.body, declared.generics)
        signature.module_name := declared.module_name
        callee := `{callee}.types.{encoding.hex(encoding.utf8(', '.join(concrete)))}`
        let request = FunctionSpecialization(callee, signature, bindings)
        request.arguments := concrete
        self.layouts.register_specialization(request)
        return request
