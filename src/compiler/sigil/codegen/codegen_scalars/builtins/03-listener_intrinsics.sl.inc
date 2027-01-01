    fn network_call_target(self, callee: string, node: Node) -> string:
        let invocation = node
        loop invocation.kind == 'ClassMemberAccess' and invocation.children.len() == 1:
            invocation := invocation.children.get(0)
        let positional: int64 = 0
        let connect = callee == 'sigil_tls_connect'
        let first_tls: int64 = connect ? 2 : 3
        let names = connect ? ['tls', 'trust'] : ['certificate', 'key']
        for part in invocation.children:
            if part.kind in ['TypeArguments', 'SourceEnd']:
                continue
            if part.kind == 'NamedArgument':
                if names.contains(part.value):
                    return callee
            else:
                if positional >= first_tls:
                    return callee
                positional += 1
        return connect ? 'sigil_net_connect' : 'sigil_net_listen'
