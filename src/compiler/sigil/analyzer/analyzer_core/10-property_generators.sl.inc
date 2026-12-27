    fn property_draw(self, anchor: Token) -> EffectOperations:
        let known = self.effect_catalog.get(PRIVATE_DRAW)
        if known is EffectOperations:
            return known
        let definition = EffectOperations('Draw', PROPERTY_DRAW)
        self.effect_catalog.set(PRIVATE_DRAW, definition)
        self.exports.effect_catalog.set(definition.canonical, definition)
        for name in ['int32', 'int64', 'float64', 'bool', 'size', 'choice']:
            let names: list[string] = []
            let arguments: list[string] = []
            let result = name
            if name in ['int32', 'int64', 'float64']:
                names := ['low', 'high']
                arguments := [name, name]
            else if name == 'choice':
                names := ['count']
                arguments := ['int32']
                result := 'int32'
            else if name == 'size':
                result := 'int32'
            let parameters: list[Node] = []
            for index in 0..names.len():
                let annotation = Node('TypeAnnotation', arguments.get(index).upper(), anchor, [])
                parameters.append(Node('Parameter', names.get(index), anchor, [annotation]))
            definition.operations.set(name, Signature(name, anchor, parameters, arguments, result, [], self.empty_generics))
            let intrinsic = Signature(`.test.draw.{name}`, anchor, parameters, arguments, result, [], self.empty_generics)
            self.register_intrinsic(intrinsic, `sigil_draw_{name}`, exported=false)
        return definition

    fn property_generator(self, name: string, source: Node, parameter: Node, kind: string,
                          draw: EffectOperations) -> Signature:
        let clauses = [source]
        let operations = draw.operations.keys()
        operations.sort()
        for operation in operations:
            let contract = draw.operations.get(operation)
            if contract is not Signature:
                continue
            let reference = Node('OperationReference', PRIVATE_DRAW, parameter.token,
                                 [Node('OperationName', operation, parameter.token, [])])
            let arguments: list[Node] = []
            let bindings: list[Node] = []
            for argument in contract.parameters:
                let binding = `.test.{operation}.{argument.value}`
                bindings.append(Node('HandlerBinding', binding, parameter.token, []))
                arguments.append(Node('Identifier', binding, parameter.token, []))
            let call = Node('CallExpression', `.test.draw.{operation}`, parameter.token, arguments)
            let action = Node('ResumeExpression', '', parameter.token, [call])
            let bound = Node('HandlerBindings', 'short', parameter.token, bindings)
            clauses.append(Node('HandlerClause', '', parameter.token, [action, reference, bound]))
        let handled = Node('HandleExpression', 'property-generator', source.token, clauses)
        let body = [Node('ReturnStatement', '', source.token, [handled])]
        return Signature(`{name} from '{parameter.value}'`, source.token, [], [], kind, body, self.empty_generics)

    fn attach_property_generators(self, test_case: Signature, written: map[string, Node]) -> None:
        let draw = self.property_draw(test_case.token)
        let add_alias = self.effect_catalog.get('Draw') is None and not self.imported_name('Draw')
        if add_alias:
            self.effect_catalog.set('Draw', draw)
        for index in 0..test_case.parameters.len():
            let parameter = test_case.parameters.get(index)
            let source = written.get(parameter.value)
            if source is Node:
                let generator = self.property_generator(test_case.name, source, parameter, test_case.parameter_types.get(index), draw)
                generator.module_name := self.module_name
                test_case.test_generators.set(index, generator)
                self.signatures.append(generator)
                self.function_body(generator)
        if add_alias:
            let _ = self.effect_catalog.remove('Draw')

    fn check_property_generators(self) -> None:
        for test_case in self.signatures:
            for generator in test_case.test_generators.values():
                let source = generator.body.get(0).children.get(0).children.get(0)
                let body = [Node('ReturnStatement', '', source.token, [source])]
                let proof = Signature(generator.name, generator.token, [], [], generator.return_type, body, self.empty_generics)
                let failure = prove_local_purity(proof, self.module_name, self.exports, self.modules, allowed_effect=PROPERTY_DRAW)
                if failure is PurityFailure:
                    self.error(source.token, 'E0375', 'A generator can perform only Draw', note=failure.description)
