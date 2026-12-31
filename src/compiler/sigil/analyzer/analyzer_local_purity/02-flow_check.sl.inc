    fn cause_place(self, cause: Cause, home: string) -> string:
        if cause.home != home:
            let unit = self.units.get(cause.home)
            if unit is ModuleExports and unit.source_filename != '':
                let parts = unit.source_filename.split('/')
                return `{parts.get(parts.len() - 1)}:{cause.line}`
        return `line {cause.line}`

    fn supplied_argument(self, unit: ModuleExports, bound: string, choices: list[string]) -> string:
        if choices.contains(bound):
            return bound
        for part in self.text_parts(bound, unit):
            let supplied = self.supplied_argument(unit, part, choices)
            if supplied != '':
                return supplied
        return ''

    fn first_impurity(self, frame: Frame) -> Option[PurityFailure]:
        let facts = frame.facts
        let choice = self.first_of(frame)
        if choice < 0:
            return None
        let fact = facts.found.get(choice)
        let causes = facts.reasons.get(choice)
        let trace = self.chain(self.ordered_causes(fact, causes).get(0), causes)
        let steps: list[Cause] = []
        for step in trace:
            # The initializer only lowers the decorator expressions. Blame
            # the source decorator and show the calls it actually makes.
            if step.callee != '':
                let label = self.flow.frames.get(int64(step.callee)).name
                if label.starts_with('.decorator.') and label.ends_with('.initialize'):
                    continue
            # A bound operation belongs to the call supplying its type.
            # Keep the concrete method as the next speaker, omitting the
            # generic body's intermediate dispatch from the explanation.
            if step.bound_type != '' and steps.len() > 0:
                let index = steps.len() - 1
                let origin = steps.get(index)
                let unit = self.units.get(origin.home)
                let concrete = step.bound_type
                # Collapse consecutive specializations that pass this same
                # argument through. A wrapper may nest it in a collection.
                loop index > 0:
                    let caller = steps.get(index - 1)
                    let home = self.units.get(caller.home)
                    if home is not ModuleExports or caller.callee == '':
                        break
                    let choices = self.frame_arguments.get(int64(caller.callee))
                    if choices is not list[string]:
                        break
                    let argument = self.supplied_argument(home, concrete, choices)
                    if argument == '':
                        break
                    concrete := argument
                    let _ = steps.pop()
                    index -= 1
                    origin := caller
                    unit := home
                if unit is ModuleExports:
                    let actual = unit.layouts.shown(concrete, source_types=true)
                    let prefix = origin.bound_type == '' ? origin.text.split(' with ').get(0) : origin.text
                    steps.set(index, Cause { ...origin, text: `{prefix} with {actual}`,
                                            bound_type: concrete, callee: step.callee })
                    continue
            steps.append(step)
        if steps.len() == 0:
            steps := trace
        let first = steps.get(0)
        let token = self.sites.get(first.site)
        if token is not Token:
            self.flow_failed := true
            return None
        let last = first
        let note = ''
        for position in 1..steps.len():
            let index = int64(last.callee)
            let name = self.names.get(index, self.flow.frames.get(index).name)
            let speaker = name == '<lambda>' ? 'The lambda' : `'{name}'`
            last := steps.get(position)
            let place = self.cause_place(last, first.home)
            let step = `{speaker} {last.text} at {place}`
            note := note == '' ? step : `{note}; {step}`
        let description = first.site == last.site ? first.text : `{first.text}, which {last.text}`
        let code = 'E0390'
        if fact.kind == 'read':
            let writer = self.writers.get(fact.subject)
            if writer is Cause:
                let place = self.cause_place(writer, first.home)
                let prefix = `It changes at {place}`
                note := note == '' ? prefix : `{prefix}; {note}`
            return PurityFailure { token: token, description: `{description}, which can change`, code: 'E0392',
                                   action: first.text, reason: last.text, note: note, copied: self.constants.contains(fact.subject) }
        if fact.kind in ['parameter', 'capture', 'handler'] and first.bound_type == '':
            code := 'E0391'
            if fact.kind == 'parameter':
                description := fact.subject == 'self' ? 'changes `self`' : `changes its parameter '{fact.subject}'`
            else if fact.kind == 'capture':
                description := 'changes a value of the function around it'
            else:
                description := 'changes a value that comes from a handler or a `perform`'
            if note == '':
                note := `The function {first.text}`
        let help = last.help
        if help == '' and fact.kind in ['capture', 'handler']:
            help := 'Remove the statement'
        return PurityFailure { token: token, description: description, code: code, action: first.text,
                               reason: last.text, note: note, help: help }

    fn scan_purity(self, signature: Signature, module_name: string, owner: string,
                   types: map[string, string] = {}) -> Option[PurityFailure]:
        let frame = self.scan_body(signature, module_name, owner, types)
        if self.flow_failed:
            return None
        self.finish_flow()
        if signature.pure:
            for part, projection in self.variant_parts:
                signature.pure_variants.set(part, projection)
        if self.checking_override:
            let direct = self.first_impurity(frame)
            if direct is PurityFailure:
                return direct
            # An override omitting pure has nowhere to check the effects of
            # a future type argument. Report that open promise only after
            # looking for a concrete effect in the overriding body itself.
            for index in 0..frame.facts.found.len():
                let fact = frame.facts.found.get(index)
                if fact.kind not in ['bound', 'promise']:
                    continue
                let causes = frame.facts.reasons.get(index)
                let cause = self.ordered_causes(fact, causes).get(0)
                let at = self.sites.get(cause.site, signature.token)
                let subject = fact.subject
                let name = subject.starts_with('$') ? subject.slice(1, subject.len()) : subject
                let target = fact.method
                let action = `calls '{name}.{target}'`
                # A pure base promises the operation for every specialization.
                # Retain it for callers that know the argument at dispatch.
                if signature.generics.names.contains(name):
                    let use = PureMethodUse { receiver: subject, bound: '@operation', name: target,
                                              subject: self.names.get(frame.index, signature.name), promised: false }
                    if not signature.pure_methods.contains(use):
                        signature.pure_methods.append(use)
                return PurityFailure { token: at, code: 'E0393', description: action, action: action, reason: name }
            return None
        for fact in frame.facts.found:
            if fact.kind in ['bound', 'promise']:
                let (receiver, variant_pattern) = self.variant_parts.get(fact.subject) ?? (fact.subject, '')
                let source = receiver
                let unit = self.units.get(module_name)
                if source.starts_with('$projection[') and unit is ModuleExports:
                    let parts = unit.layouts.arguments(source)
                    if parts.len() == 3:
                        source := parts.get(0)
                let parameter = source.starts_with('$') ? source.slice(1, source.len()) : source
                let layout = self.classes.get(owner)
                if (not signature.pure or frame.index != 0 or
                    not signature.generics.names.contains(parameter) and
                    (layout is not ClassLayout or not layout.generics.names.contains(parameter))):
                    self.flow_failed := true
                    return None
                let use = PureMethodUse { receiver: receiver, bound: '@operation', name: fact.method,
                                          subject: self.names.get(frame.index, signature.name), promised: false,
                                          variant_pattern: variant_pattern,
                                          variant_part: variant_pattern == '' ? '' : fact.subject }
                if not signature.pure_methods.contains(use):
                    signature.pure_methods.append(use)
        return self.first_impurity(frame)

    pub fn scan_operation(self, kind: string, operation: string, token: Token, module_name: string) -> Option[PurityFailure]:
        let frame = self.flow.create(operation)
        let site = Node('CallExpression', operation, token, [])
        let value = self.flow.outside(AliasRoot { kind: 'parameter', owner: 'self', frame: frame.index })
        if operation == 'default':
            let _ = self.scan_default(frame, site, module_name, kind)
        else if operation == 'equals':
            self.compare(frame, site, module_name, kind, value, value)
        else if operation == 'copy()':
            self.copy_keys(frame, site, module_name, kind, value)
        else:
            let cells = operation in ['compare', 'add', 'subtract', 'multiply', 'divide'] ? [value, value] : [value]
            let _ = self.operate(frame, site, module_name, kind, operation, cells)
        if self.flow_failed:
            return PurityFailure { token: token }
        self.finish_flow()
        for fact in frame.facts.found:
            if fact.kind in ['bound', 'promise']:
                return PurityFailure { token: token }
        return self.first_impurity(frame)

    # Analyze the implicit lambda of a method value. Its self is captured,
    # while the method parameters are supplied by the caller of the lambda.
    fn scan_method_callback(self, callback: MethodCallback, owner: ClassLayout, method: ClassMethod,
                            types: map[string, string], module_name: string) -> Option[PurityFailure]:
        let frame = self.flow.create('<lambda>')
        let site = callback.member
        let signature = method.signature
        let home = self.units.get(owner.module_name)
        if home is not ModuleExports or method.is_abstract:
            return PurityFailure { token: site.token }
        let arguments: map[string, int64] = {}
        if not callback.is_static:
            let captured = self.flow.arena.make(opaque=true)
            frame.captured.append(captured)
            arguments.set('self', captured)
        for index in 0..signature.parameters.len():
            let parameter = signature.parameters.get(index)
            let actual = home.layouts.substitute(signature.parameter_types.get(index), types)
            self.parameter(frame, parameter, actual, owner.module_name)
            arguments.set(parameter.value, frame.parameters.get(parameter.value, -1))
        let callee = self.scan_body(signature, owner.module_name, owner.name, types)
        if self.flow_failed:
            return PurityFailure { token: site.token }
        let verb = callback.owner == owner.name ? 'calls' : 'can call the override'
        let text = `{verb} '{owner.node.value}.{site.value}'`
        let call = LocalCall(callee.index, arguments, self.reason(site, module_name, text, `{callee.index}`))
        call.result := self.flow.arena.make(opaque=true, fresh=self.flow.step)
        self.link_call(frame, callee, call)
        self.give(frame, call.result)
        frame.done := true
        self.finish_flow()
        if self.flow_failed:
            return PurityFailure { token: site.token }
        for fact in frame.facts.found:
            if fact.kind in ['bound', 'promise']:
                return PurityFailure { token: site.token }
        return self.first_impurity(frame)
