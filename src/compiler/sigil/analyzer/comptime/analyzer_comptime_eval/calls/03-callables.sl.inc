    fn remember_callable(self, routine: Signature, captured: Option[ConstantScope], address: string,
                         hint: string) -> Result[ConstantValue, ConstantProblem]:
        let kind = self.records.is_callable_kind(hint) ? hint :
            self.records.apply_type('Callable', [...routine.parameter_types, routine.return_type])
        let value = ConstantValue(kind)
        value.closure_index := self.closures.len()
        self.closures.append(ConstantClosure(routine, captured, address))
        return Ok(value)

    fn local_callable(self, node: Node, scope: ConstantScope, hint: string) -> Result[ConstantValue, ConstantProblem]:
        let headed = node.children.len() >= 5 and node.children.get(0).kind == 'Parameters'
        let parameters: list[Node] = headed ? node.children.get(0).children : []
        let body = headed ? node.children.get(2).children : node.children
        let expected = self.records.is_callable_kind(hint) ? self.records.arguments(hint) : []
        let kinds: list[string] = []
        if headed and node.children.get(4).children.len() != 0:
            return Err(effectful())
        for parameter in parameters:
            let kind = parameter.children.len() > 0 ? self.bound_annotation(parameter.children.get(0), scope) : ''
            if kind == '' and kinds.len() + 1 < expected.len():
                kind := expected.get(kinds.len())
            if kind == '':
                return Err(unsupported(parameter))
            kinds.append(kind)
        let result = expected.len() > 0 ? expected.get(expected.len() - 1) : 'none'
        let declared = headed and node.children.get(1).children.len() != 0
        if declared:
            result := self.bound_annotation(node.children.get(1).children.get(0), scope)
            if result == '':
                return Err(unsupported(node))
        if node.kind == 'LambdaExpression' and body.len() == 1 and body.get(0).kind != 'ReturnStatement':
            if not declared and expected.len() == 0:
                result := 'Unknown'
            body := [Node('ReturnStatement', '', node.token, body)]
        let routine = Signature(node.value, node.token, parameters, kinds, result, body, GenericParameters())
        routine.module_name := self.comptime_module
        return self.remember_callable(routine, scope, self.comptime_module, hint)
