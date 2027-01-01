    fn constant_condition(self, clause: Node, locals: ConstantScope, depth: int64,
                          label: string) -> Result[None, ConstantProblem]:
        let condition = try self.evaluate(clause.children.get(0), locals, depth, 'bool')
        if condition.number == 0:
            return Err(constant_failure(`{label} failed`))
        return Ok(None)

    fn constant_pipe(self, node: Node, caller: ConstantScope, depth: int64,
                     hint: string) -> Result[ConstantValue, ConstantProblem]:
        # Evaluate the input before the stage and only once, even when
        # lowering a placeholder nested in a larger expression.
        let source = node.children.get(0)
        let stage = node.children.get(1)
        let input = try self.evaluate(source, caller, depth)
        let scope = ConstantScope({'.pipe': input}, caller)
        scope.method_class := caller.method_class
        scope.constructing := caller.constructing
        let value = Node('Identifier', '.pipe', source.token, [])
        let member = stage.kind == 'ClassMemberAccess' or stage.kind == 'IndexedCall' and stage.children.len() == 1 or (
            stage.kind == 'ReceiverMember' and stage.children.get(0).kind == 'IndexExpression' and
            stage.children.get(1).kind == 'ClassMemberAccess' and stage.children.get(1).children.len() == 0)
        let lowered = member or stage.kind in ['Identifier', 'CallExpression'] ?
            lower_pipe_stage(stage, value, member ? stage.token : node.token) : replace_pipe_placeholder(stage, value)
        return self.evaluate(lowered, scope, depth, hint)
