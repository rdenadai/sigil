    fn suspension_prefix_control(self, statement: Node, saved: list[Node]) -> bool:
        if statement.kind not in ['LoopStatement', 'ForStatement', 'ConditionalStatement']:
            return false
        let local_names: set[string] = {}
        for declaration in saved:
            let kind = self.node_kind(declaration)
            if self.suspension_value(kind) or kind == 'string':
                local_names.add(declaration.value)
        return self.suspension_quiet_statement(statement, local_names, false)

    fn suspension_quiet_statement(self, statement: Node, local_names: set[string], in_loop: bool) -> bool:
        if statement.kind == 'LoopStatement':
            for condition in statement.children.get(0).children:
                if not self.effect_factory_quiet(condition):
                    return false
            return self.suspension_quiet_block(statement.children.get(1).children, local_names, true)
        if statement.kind == 'ForStatement':
            let source = statement.children.get(1)
            if source.kind != 'RangeExpression':
                return false
            for bound in source.children:
                if not self.effect_factory_quiet(bound):
                    return false
            return self.suspension_quiet_block(statement.children.get(2).children, local_names, true)
        if statement.kind == 'ConditionalStatement':
            for branch in statement.children:
                let alternate = branch.kind == 'ElseStatement'
                if not alternate and not self.effect_factory_quiet(branch.children.get(0)):
                    return false
                let body = alternate ? branch.children : branch.children.get(1).children
                if not self.suspension_quiet_block(body, local_names, in_loop):
                    return false
            return true
        if statement.kind in ['BreakStatement', 'ContinueStatement']:
            return in_loop
        if statement.kind == 'AssignmentExpression':
            let target = statement.children.get(0)
            return (target.kind == 'Identifier' and target.value in local_names and
                    self.effect_factory_quiet(statement.children.get(1)))
        if statement.kind == 'CallExpression' and statement.value == 'print':
            for argument in statement.children:
                if not self.effect_factory_quiet(argument):
                    return false
            return true
        return false

    fn suspension_quiet_block(self, statements: list[Node], local_names: set[string], in_loop: bool) -> bool:
        for statement in statements:
            if not self.suspension_quiet_statement(statement, local_names, in_loop):
                return false
        return true
