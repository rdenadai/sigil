    # The parser keeps ambiguous brackets as indexes. Only reinterpret
    # them after resolving the receiver as a class in the type namespace.
    fn bracket_type(self, item: Node) -> Option[Node]:
        if item.kind == 'Identifier' and item.children.len() == 0:
            return Node('TypeAnnotation', item.value, item.token, [])
        if item.kind == 'Identifier' and item.children.len() == 1 and item.children.get(0).kind == 'TypeArguments':
            return Node('TypeAnnotation', item.value, item.token, item.children.get(0).children)
        if item.kind == 'ClassMemberAccess':
            let path = item.value
            let current = item
            loop current.children.len() == 1:
                current := current.children.get(0)
                if current.kind != 'ClassMemberAccess':
                    return None
                path := `{path}.{current.value}`
            if current.children.len() == 0:
                return Node('TypeAnnotation', path, item.token, [])
        if item.kind == 'IndexExpression' and item.children.len() == 2:
            let name = self.bracket_type(item.children.get(0))
            let inner = self.bracket_type(item.children.get(1))
            if name is Node and name.children.len() == 0 and inner is Node:
                return Node('TypeAnnotation', name.value, name.token, [inner])
        return None

    # Connect individual type parameters across calls. Only an edge
    # that wraps a parameter in a type constructor makes a cycle grow.
    fn parameter_key(self, signature: Signature, parameter: string) -> string:
        return `{signature.module_name}:{signature.token.line}:{signature.token.column}:{parameter}`

    fn track_type_arguments(self, token: Token, target: Signature, bindings: map[string, string]) -> None:
        let caller = self.current_signature
        if caller is not Signature or self.active_generics.names.len() == 0:
            return
        for key in bindings.keys():
            let actual = bindings.get(key, '')
            if not actual.contains('$'):
                continue
            let destination = self.parameter_key(target, key)
            let pending = [actual]
            let seen: set[string] = {}
            loop pending.len() > 0:
                let kind = pending.pop() ?? ''
                if seen.contains(kind):
                    continue
                seen.add(kind)
                if kind.starts_with('$') and self.active_generics.names.contains(kind.slice(1, kind.len())):
                    let source = self.parameter_key(caller, kind)
                    let edges = self.type_flows.get(source, {})
                    edges.add(destination)
                    self.type_flows.set(source, edges)
                    if kind != actual:
                        self.growing_flows.append((source, destination, token, target.name))
                else:
                    for child in self.records.arguments(kind):
                        pending.append(child)

    fn check_type_flows(self) -> None:
        for edge in self.growing_flows:
            let (source, destination, token, name) = edge
            let pending = [destination]
            let seen: set[string] = {}
            loop pending.len() > 0:
                let key = pending.pop() ?? ''
                if key == source:
                    self.error(token, 'E0379', `Generic specialization of '{name}' recursively expands type arguments`)
                    return
                if seen.contains(key):
                    continue
                seen.add(key)
                for target in self.type_flows.get(key, {}):
                    pending.append(target)
