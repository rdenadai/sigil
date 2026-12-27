    fn constant_regex_program(self, kind: string, program: Regex) -> ConstantValue:
        # The standard Regex object keeps this program in a private list[int32] field.
        let value = ConstantValue(kind, frozen=true)
        value.regex_program := program
        return value

    fn constant_regex_pattern(self, pattern: ConstantValue) -> Result[Result[Regex, RegexError], ConstantProblem]:
        self.steps += pattern.text.len()
        if self.steps > MAX_STEPS:
            return Err(step_limit())
        return Ok(regex.parse(pattern.text))

    fn constant_regex_compile(self, pattern: ConstantValue, kind: string) -> Result[ConstantValue, ConstantProblem]:
        let parsed = try self.constant_regex_pattern(pattern)
        return match parsed:
            Ok(program) => Ok(self.constant_regex_program(kind, program))
            Err(issue) => Err(ConstantProblem { code: 'E0408', note: `in 'compile'`,
                                               message: `the evaluation failed: Runtime error: regex.compile: {issue.message} (position {issue.position})` })

    fn constant_regex_parse(self, pattern: ConstantValue, kind: string) -> Result[ConstantValue, ConstantProblem]:
        let parsed = try self.constant_regex_pattern(pattern)
        let arguments = self.records.arguments(kind)
        return match parsed:
            Ok(program) => Ok(ConstantValue(kind, items=[self.constant_regex_program(arguments.get(0), program)], variant='Ok'))
            Err(issue) => Ok(ConstantValue(kind, variant='Err', items=[
                ConstantValue(arguments.get(1), fields=['message', 'position'],
                              items=[string_value(issue.message), ConstantValue('int64', issue.position)])
            ]))

    fn constant_regex_match(self, node: Node, receiver: ConstantValue,
                            text: ConstantValue) -> Result[ConstantValue, ConstantProblem]:
        let program = receiver.regex_program
        if program is not Regex:
            return Err(unsupported(node))
        self.steps += text.text.len()
        if self.steps > MAX_STEPS:
            return Err(step_limit())
        return Ok(boolean_value(program.match(text.text)))

    fn constant_regex_find(self, node: Node, receiver: ConstantValue, text: ConstantValue,
                           kind: string) -> Result[ConstantValue, ConstantProblem]:
        let field = self.constant_object_index(receiver, 'program')
        if field < 0:
            return Err(unsupported(node))
        let program = receiver.items.get(field).regex_program
        if program is not Regex:
            return Err(unsupported(node))
        self.steps += text.text.len()
        if self.steps > MAX_STEPS:
            return Err(step_limit())
        let found = program.find(text.text)
        if found is not Match:
            return Ok(ConstantValue(kind))
        let value = ConstantValue(self.records.arguments(kind).get(0))
        value.regex_match := found
        return Ok(ConstantValue(kind, items=[value]))

    fn constant_regex_location(self, node: Node, receiver: ConstantValue, member: string) -> Result[ConstantValue, ConstantProblem]:
        let found = receiver.regex_match
        if found is not Match:
            return Err(unsupported(node))
        if member == 'start':
            return Ok(ConstantValue('int64', found.start()))
        if member == 'end':
            return Ok(ConstantValue('int64', found.end()))
        self.steps += found.end() - found.start()
        if self.steps > MAX_STEPS:
            return Err(step_limit())
        return Ok(string_value(found.text()))
