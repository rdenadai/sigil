    pub fn builtin_function(self, name: string) -> bool:
        return name in ['print', 'input', 'range', 'iter', 'next', 'take', 'skip', 'transform',
                        'filter', 'to_list', 'reduce', 'each', 'Ok', 'Err', 'len', 'abs',
                        'hash', 'clone', 'reversed', 'min', 'max', 'spawn', 'cancel', 'sum', 'some', 'every']

    # Built-ins added after code could already use their names: an import of such a name wins.
    pub fn shadowable_builtin(self, name: string) -> bool:
        return name in ['sum', 'some', 'every']

    # src/analyzer/type_system/resolution.py. Names are collected before
    # signatures so a value used as a type has the same error in every slot.
    pub fn collect_value_names(self, nodes: list[Node]) -> None:
        for node in nodes:
            if node.kind in ['VariableDeclaration', 'ConstantDeclaration']:
                self.value_names.set(node.value, 'a variable')
            else if node.kind in ['FunctionDeclaration', 'MainDeclaration']:
                self.value_names.set(node.value, 'a function')
            else if node.kind == 'EffectDeclaration':
                self.value_names.set(node.value, 'an effect')

    fn bare_type_issue(self, node: Node) -> Option[AnalysisIssue]:
        let example = match node.value:
            'LIST' => 'list[int32]'
            'SET' => 'set[int32]'
            'MAP' => 'map[string, int32]'
            'TUPLE' => 'tuple[int32, string]'
            'ARRAY' => 'array[int32, 3]'
            'CALLABLE' => 'Callable[int32, string]'
            'Iterator' => 'Iterator[int32]'
            'Option' => 'Option[int32]'
            'Range' => 'Range[int32]'
            'Result' => 'Result[int32, string]'
            'UNION' => 'Union[int32, string]'
            _ => ''
        if example == '':
            return None
        let name = example.split('[').get(0)
        let tick = '`'
        return AnalysisIssue { token: node.token, code: 'E0372', message: `Type '{name}' needs type arguments, as in {tick}{example}{tick}` }

    fn unresolved_type(self, node: Node) -> AnalysisIssue:
        let name = node.value
        let count = node.children.len()
        if count == 0:
            let bare = self.bare_type_issue(node)
            if bare is AnalysisIssue:
                return bare
            let role = self.value_names.get(name, '')
            let builtin = self.prelude.get(name)
            if role == '' and (self.builtin_function(name) or builtin is Node and builtin.kind == 'FunctionDeclaration'):
                role := 'a function'
            if role != '':
                return AnalysisIssue { token: node.token, code: 'E0361', message: `'{name}' is {role}, not a type` }
            return AnalysisIssue { token: node.token, code: 'E0361', message: `Unknown type '{name}'` }
        if name == 'cfn':
            return AnalysisIssue { token: node.token, code: 'E0350', message: 'cfn[...] is a C function pointer: only a parameter of an extern import can have this type' }
        let arity = match name.lower():
            'iterator' => 1
            'list' => 1
            'map' => 2
            'option' => 1
            'range' => 1
            'result' => 2
            'set' => 1
            _ => 0
        if arity != 0:
            let written = node.token.value
            return AnalysisIssue { token: node.token, code: 'E0372', message: `Generic type '{written}' expects {arity} argument(s), got {count}` }
        return AnalysisIssue { token: node.token, code: 'E0361', message: `Unknown generic type '{name}'` }
