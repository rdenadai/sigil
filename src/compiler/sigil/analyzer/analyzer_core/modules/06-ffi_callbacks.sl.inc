    fn nested_c_callback(self, annotation: Node) -> bool:
        for child in annotation.children:
            if child.kind == 'TypeAnnotation' and (child.value == 'cfn' or self.nested_c_callback(child)):
                return true
        return false

    fn c_callback_type(self, annotation: Node, parameter: Node, declaration: Token) -> string:
        let types: list[string] = []
        let failed = false
        for child in annotation.children:
            let kind = self.annotation(child)
            failed := failed or kind == ''
            types.append(kind)
        if failed:
            return ''
        if types.len() == 0:
            self.error(annotation.token, 'E0350', 'cfn requires the return type, as in cfn[int32] for a callback with no parameters')
            return ''
        for index in 0..types.len():
            let kind = types.get(index)
            if not is_c_scalar(kind) and not is_c_pointer(kind) and (kind != 'none' or index + 1 != types.len()):
                self.error(declaration, 'E0350',
                           `Parameter '{parameter.value}' has type {type_source(annotation)}; a C callback takes and returns C scalars, ptr[T] or cstring`,
                           help='A C callback can also return None')
                return ''
        return self.records.apply_type('cfn', types)

    fn callback_captures(self, node: Node, parameters: set[string]) -> bool:
        if node.kind == 'LambdaExpression':
            let scope = parameters.clone()
            for parameter in node.children.get(0).children:
                scope.add(parameter.value)
            return self.callback_captures(node.children.get(2).children.get(0), scope)
        if node.kind in ['Identifier', 'ClassMemberAccess', 'CallExpression', 'IndexedCall'] and not parameters.contains(node.value):
            let found = self.lookup(node.value)
            if found >= 0 and self.bindings.get(found).scope != 'module':
                return true
        for child in node.children:
            if self.callback_captures(child, parameters):
                return true
        return false

    fn invalid_c_callback(self, node: Node) -> string:
        self.error(node.token, 'E0350', 'A C callback must name a top-level function or be a lambda that captures nothing',
                   help='C calls a plain function pointer, which cannot carry captured values or type arguments')
        return ''

    fn c_callback_argument(self, node: Node, expected: string) -> string:
        let required = self.records.arguments(expected)
        if node.kind == 'LambdaExpression':
            if self.callback_captures(node, {}):
                return self.invalid_c_callback(node)
            let context = self.records.apply_type('Callable', required)
            let previous = self.callback_lambda
            self.callback_lambda := true
            let actual = self.lambda_type(node, context)
            self.callback_lambda := previous
            if actual == '':
                return ''
            if self.records.arguments(actual) != required:
                self.error(node.token, 'E0350', `Callback of type <lambda> does not match {expected}`,
                           help='A C callback has exactly the parameter and return types of its cfn type')
                return ''
            self.annotate(node, expected, '@ffi-callback-lambda', actual)
            return expected
        if node.kind != 'Identifier' or self.lookup(node.value) >= 0:
            return self.invalid_c_callback(node)
        let index = self.functions.get(node.value, -1)
        let signature = index < 0 ? self.imported_functions.get(node.value) : self.signatures.get(index)
        if signature is Signature and signature.generics.names.len() != 0:
            self.error(node.token, 'E0372', `Generic function '{node.value}' requires explicit specialization`)
            return self.invalid_c_callback(node)
        if signature is not Signature or signature.c_variadic or signature.proof_only or signature.name == 'main':
            return self.invalid_c_callback(node)
        if signature.asynchronous:
            self.error(node.token, 'E0351', 'A C callback cannot be async')
            return ''
        let effects = signature.effects.clone()
        effects.sort()
        if effects.len() != 0:
            self.error(node.token, 'E0351', `A C callback must be effect-pure, but it has {', '.join(effects)}`)
            return ''
        let actual = signature.parameter_types.clone()
        actual.append(signature.return_type)
        if actual != required:
            self.error(node.token, 'E0350', `Callback of type {signature.name} does not match {expected}`,
                       help='A C callback has exactly the parameter and return types of its cfn type')
            return ''
        self.c_callback_references.append(FunctionReference(signature, node.token))
        self.annotate(node, expected, '@ffi-callback', signature.name, variant=signature.module_name)
        return expected
