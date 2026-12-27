    fn generic_local_prefix(self, binding: int64) -> string:
        return `.local.generic.{binding}.`

    fn generic_local_slot_name(self, binding: int64, arguments: list[string]) -> string:
        return `{self.generic_local_prefix(binding)}{encoding.hex(encoding.utf8(','.join(arguments)))}`

    fn local_callable_slot(self, node: Node, info: Option[Annotation]) -> Option[StorageSlot]:
        if info is Annotation and info.reference_module in ['@local-function', '@local-function-reference']:
            let request = self.specializations.get(key(node.kind, node.token, node.value))
            if request is SpecializedCall:
                let types: list[string] = []
                for argument in request.arguments:
                    types.append(self.resolve_kind(argument))
                return self.values.get(self.generic_local_slot_name(info.binding_index, types))
        return self.local_or_global(node.value)

    fn generic_local_owner(self, written: string) -> int64:
        return written == '' ? -1 : int64(written)

    fn generic_local_requests(self) -> map[int64, list[LocalRequest]]:
        let requests: map[int64, list[LocalRequest]] = {}
        for request in self.unit.analysis.specialized_calls:
            let info = self.kinds.get(key(request.kind, request.token, request.value))
            if (info is Annotation and info.binding_index >= 0 and
                info.reference_module in ['@local-function', '@local-function-reference']):
                let owner = self.generic_local_owner(info.variant)
                let group = requests.get(owner)
                let use = LocalRequest { binding: info.binding_index, call: request }
                if group is list[LocalRequest]:
                    group.append(use)
                else:
                    requests.set(owner, [use])
        return requests

    fn generic_local_ancestors(self, declaration: Annotation, declarations: map[int64, Annotation]) -> list[Annotation]:
        let result: list[Annotation] = []
        let next = declarations.get(self.generic_local_owner(declaration.reference_name))
        loop next is Annotation:
            result.append(next)
            next := declarations.get(self.generic_local_owner(next.reference_name))
        return result

    fn local_variant_context(self, request: LocalRequest, context: map[string, string],
                             declarations: map[int64, Annotation], node: Node) -> Result[Option[LocalContext], CodegenError]:
        let declaration = declarations.get(request.binding)
        if declaration is not Annotation:
            return Ok(None)
        let arguments: list[string] = []
        for argument in request.call.arguments:
            let kind = self.unit.analysis.records.substitute(argument, context)
            if kind.contains('$'):
                return Ok(None)
            if self.unit.analysis.records.specialization_grows(kind):
                return Err(unsupported(node))
            arguments.append(kind)
        let bindings = self.substitutions.clone()
        for ancestor in self.generic_local_ancestors(declaration, declarations):
            for name in ancestor.variant.split(','):
                let parameter = `${name}`
                let value = context.get(parameter, '')
                if value == '' or value.contains('$'):
                    return Ok(None)
                bindings.set(parameter, value)
        let names = declaration.variant.split(',')
        for index in 0..names.len():
            bindings.set(`${names.get(index)}`, arguments.get(index))
        return Ok(LocalContext { binding: request.binding, arguments: arguments, substitutions: bindings })

    fn queue_local_contexts(self, requests: list[LocalRequest], context: map[string, string],
                            declarations: map[int64, Annotation], queue: list[LocalContext], seen: set[string],
                            node: Node) -> Result[None, CodegenError]:
        for request in requests:
            let next = try self.local_variant_context(request, context, declarations, node)
            if next is LocalContext:
                let names = next.substitutions.keys()
                names.sort()
                let fields: list[string] = []
                for name in names:
                    fields.append(`{name}={next.substitutions.get(name, '')}`)
                if seen.add(`{next.binding}:{','.join(fields)}`):
                    queue.append(next)
        return Ok(None)

    fn generic_local_contexts(self, node: Node, declaration: Annotation) -> Result[list[LocalContext], CodegenError]:
        let declarations: map[int64, Annotation] = {}
        for info in self.kinds.values():
            if info.reference_module == '@local-generic-function':
                declarations.set(info.binding_index, info)
        let requests = self.generic_local_requests()
        let ancestors = self.generic_local_ancestors(declaration, declarations)
        let queue: list[LocalContext] = []
        let result: list[LocalContext] = []
        let seen: set[string] = {}
        try self.queue_local_contexts(requests.get(-1, []), self.substitutions, declarations, queue, seen, node)
        for ancestor in ancestors:
            try self.queue_local_contexts(requests.get(ancestor.binding_index, []), self.substitutions, declarations, queue, seen, node)
        let index: int64 = 0
        loop index < queue.len():
            let context = queue.get(index)
            index += 1
            if context.binding == declaration.binding_index:
                let matches = true
                for ancestor in ancestors:
                    for name in ancestor.variant.split(','):
                        let parameter = `${name}`
                        if context.substitutions.get(parameter, '') != self.substitutions.get(parameter, ''):
                            matches := false
                if matches:
                    result.append(context)
            try self.queue_local_contexts(requests.get(context.binding, []), context.substitutions, declarations, queue, seen, node)
        return Ok(result)

    fn declare_generic_local(self, node: Node, declaration: Annotation, parameters: list[Node], body: list[Node],
                             captures: LocalCaptures) -> Result[None, CodegenError]:
        let variants: list[LocalVariant] = []
        for context in try self.generic_local_contexts(node, declaration):
            let binding = self.generic_local_slot_name(declaration.binding_index, context.arguments)
            let kind = self.unit.analysis.records.substitute(declaration.inferred, context.substitutions)
            let routine = try self.local_routine(node, kind, parameters, body, captures.shape, context.substitutions)
            variants.append(LocalVariant(binding, kind, routine, context.substitutions))
        if variants.len() == 0:
            return Ok(None)
        let previous = self.substitutions
        for variant in variants:
            let name = variant.routine.label
            if self.native_declarations.get(name.slice(1, name.len())) is None:
                self.substitutions := variant.substitutions
                let lowered = self.define_local_callable(variant.routine, variant.kind, captures, variants)
                self.substitutions := previous
                try lowered
        let first = variants.get(0).routine.label
        let environment = self.capture_environment(first.slice(1, first.len()), captures.shape, captures.values)
        for position in 0..variants.len():
            let variant = variants.get(position)
            let closure = self.packed_callable(variant.kind, variant.routine.label, environment)
            self.bind_local_callable(variant.binding, Operand { ...closure, owned: position == 0 }, variant.routine)
        return Ok(None)
