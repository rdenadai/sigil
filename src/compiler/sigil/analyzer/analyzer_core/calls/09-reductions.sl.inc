    # sum, some, every, and min and max of one argument (SEP-008). A collection gives the value itself. An iterator
    # can fail, so it gives a Result, as the other terminal stages do.
    fn reduction_call(self, node: Node) -> string:
        let name = node.value
        let arguments: list[Node] = []
        let anchors: list[Token] = []
        let spread = false
        for argument in node.children:
            if argument.kind == 'SpreadExpression':
                if not self.expand_spread(argument, arguments):
                    return ''
                spread := true
                loop anchors.len() < arguments.len():
                    anchors.append(argument.token)
            else if argument.kind == 'NamedArgument':
                self.error(argument.token, 'E0306', `'{name}' takes no named arguments`, help='Pass the values by position')
                return ''
            else if argument.kind == 'TypeArguments':
                self.skip(argument.token)
                return ''
            else:
                arguments.append(argument)
                anchors.append(argument.token)
        let tests = name in ['some', 'every']
        if arguments.len() < 1 or arguments.len() > (tests ? 2 : 1):
            let expected = tests ? '1 or 2' : '1'
            self.error(node.token, 'E0306', `{name} expects {expected} argument(s), got {arguments.len()}`,
                       help=tests ? 'Pass a source and an optional predicate' : 'Pass one source')
            return ''
        let source = self.expression_type(arguments.get(0))
        if source == '':
            return ''
        return self.reduced(node, arguments, anchors, source, spread)

    fn reduced(self, node: Node, arguments: list[Node], anchors: list[Token], written: string, spread: bool) -> string:
        let name = node.value
        let tests = name in ['some', 'every']
        let source = written
        let layout = self.classes.get(self.records.base(source))
        if layout is ClassLayout:
            source := self.class_iterator(arguments.get(0), source, layout, 'iter',
                                          `{name} expects an iterable source`, 'E0307')
            if source == '':
                return ''
        let family = self.records.base(source)
        let element = ''
        # Only a collection that is known here cannot fail.
        let fallible = layout is ClassLayout or family == 'Iterator'
        if family in ['list', 'array', 'set', 'tuple...', 'range', 'Iterator']:
            element := self.iterator_element(source)
        else if source.starts_with('$') or self.records.protocol_layout(source) is RecordLayout:
            element := self.records.iteration_bound_element(source, CORE_ITERABLE, self.active_generics)
            fallible := true
        if element == '':
            let shown = self.records.shown(written, source_types=true)
            let method = name == 'some' ? 'any' : name == 'every' ? 'all' : name
            let help = family == 'Matrix' ? ''.join(['A matrix has its own method: m.', method, '()']) :
                'Pass a list, array, set, variadic tuple, range, or iterator'
            if not tests and name != 'sum':
                help := `{help}, or two values: {name}(a, b)`
            self.error(anchors.get(0), 'E0307', `{name} expects a collection or an iterator, got {shown}`, help=help)
            return ''
        if not self.check_iteration_element(element, node.token):
            return ''
        let stored = refinement_storage(element)
        let value = ''
        if name == 'sum':
            if stored not in ['int8', 'int32', 'int64', 'byte', 'float32', 'float64']:
                self.error(node.token, 'E0307', `sum expects numbers, got {self.records.shown(element, source_types=true)}`,
                           help='Use reduce(source, seed, add) for other values')
                return ''
            value := stored == 'byte' ? 'int32' : stored
        else if tests:
            if arguments.len() == 2:
                if not self.check_predicate(node, arguments.get(1), anchors.get(1), element):
                    return ''
            else if stored != 'bool':
                self.error(node.token, 'E0307', `{name} expects bool values, got {self.records.shown(element, source_types=true)}`,
                           help=`Pass a predicate: {name}(source, lambda value => ...)`)
                return ''
            value := 'bool'
        else:
            let display = self.records.shown(stored, source_types=true)
            let message = `{name} expects values that have an order, got {display}`
            let problem = self.records.order_problem(stored, self.active_generics)
            if problem is OrderProblem:
                self.error(node.token, 'E0307', message, note=problem.note, help=problem.help)
                return ''
            self.check_order_effects(stored, node.token, 'E0307', message)
            value := self.records.apply_type('Option', [stored])
        let result = fallible ? self.records.apply_type('Result', [value, PIPELINE_ERROR_KIND]) : value
        self.annotate(node, result, '@reduction', variant=element)
        return result

    fn check_predicate(self, node: Node, callback: Node, anchor: Token, element: string) -> bool:
        let name = node.value
        if callback.kind == 'LambdaExpression' and callback.children.get(0).children.len() != 1:
            self.error(anchor, 'E0307', `{name} expects a unary predicate`)
            return false
        if callback.kind == 'Identifier' and self.lookup(callback.value) < 0:
            let index = self.functions.get(callback.value, -1)
            let target = index < 0 ? self.imported_functions.get(callback.value) : self.signatures.get(index)
            if target is Signature and (target.effects.len() > 0 or target.blocking):
                self.error(anchor, 'E0375', `{name} predicate must be effect-set pure`)
                return false
        let kind = self.expression_type(callback, self.records.apply_type('Callable', [element, 'bool']))
        if kind == '':
            return false
        let types = self.records.arguments(kind)
        if not self.records.is_callable_kind(kind) or types.len() != 2:
            self.error(anchor, 'E0307', `{name} expects a unary predicate`)
            return false
        if callable_effects(kind).len() != 0:
            self.error(anchor, 'E0375', `{name} predicate must be effect-set pure`)
            return false
        if types.get(0) != element or types.get(1) != 'bool':
            self.error(anchor, 'E0307', `{name} predicate must take an element and return bool`)
            return false
        return true
