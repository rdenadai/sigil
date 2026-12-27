    fn constant_regex_program(self, kind: string, program: Regex) -> ConstantValue:
        # The standard Regex object keeps this program in a private list[int32] field.
        let value = ConstantValue(kind, frozen=true)
        value.regex_program := program
        return value

    fn constant_regex_compile(self, pattern: ConstantValue, kind: string) -> Result[ConstantValue, ConstantProblem]:
        self.steps += pattern.text.len()
        if self.steps > MAX_STEPS:
            return Err(step_limit())
        return match regex.parse(pattern.text):
            Ok(program) => Ok(self.constant_regex_program(kind, program))
            Err(issue) => Err(ConstantProblem { code: 'E0408', note: `in 'compile'`,
                                               message: `the evaluation failed: Runtime error: regex.compile: {issue.message} (position {issue.position})` })

    fn constant_regex_match(self, node: Node, receiver: ConstantValue,
                            text: ConstantValue) -> Result[ConstantValue, ConstantProblem]:
        let program = receiver.regex_program
        if program is not Regex:
            return Err(unsupported(node))
        self.steps += text.text.len()
        if self.steps > MAX_STEPS:
            return Err(step_limit())
        return Ok(boolean_value(program.match(text.text)))
