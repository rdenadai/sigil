    fn class_iterator(self, source: Node, kind: string, layout: ClassLayout, name: string,
                      message: string = 'Value is not iterable', code: string = 'E0300') -> string:
        if self.constructor:
            self.skip(source.token)
            return ''
        let owner = self.find_class_owner(layout, name, true)
        let method = owner is ClassLayout ? owner.methods.get(name) : None
        let declaration = name == 'reversed' ? 'fn reversed(self) -> Iterator[T]' : 'fn iter(self) -> Iterator[T]'
        if method is not ClassMethod or owner is not ClassLayout:
            let apostrophe = '\''
            self.error(source.token, code, message,
                       help=''.join(['Declare `', declaration, '` in ', apostrophe, layout.node.value, apostrophe]))
            return ''
        let signature = self.member_signature(kind, owner, method)
        if method.is_static or signature.parameters.len() != 0 or self.records.base(signature.return_type) != 'Iterator':
            let shown = self.records.shown(kind, source_types=true)
            self.error(source.token, code, message,
                       note=`'{shown}.{name}' does not have the signature that the built-in operation calls`,
                       help=''.join(['Declare it as `', declaration, '`, or give the method another name']))
            return ''
        let call = Node('CallExpression', name, source.token, [])
        if name != 'iter_keys' and not self.can_access_class_member(owner, method.public, call, 'method'):
            return ''
        self.depend_on_class(layout)
        self.track_blocking_call(call, method.signature)
        return self.call_signature(call, signature, '')
