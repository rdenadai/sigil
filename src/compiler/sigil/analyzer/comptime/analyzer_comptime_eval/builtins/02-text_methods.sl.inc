    fn evaluate_text_method(self, receiver: ConstantValue, member: Node, signature: Signature,
                            locals: ConstantScope, depth: int64) -> Result[ConstantValue, ConstantProblem]:
        let supplied: map[int64, ConstantValue] = {}
        let count = member.children.len()
        if signature.parameters.len() != count:
            return Err(unsupported(member))
        for index in 0..count:
            let argument = member.children.get(index)
            let named = argument.kind == 'NamedArgument'
            let position = named ? signature.parameter_index(argument.value) : index
            if position < 0 or position in supplied:
                return Err(unsupported(argument))
            let expression = named ? argument.children.get(0) : argument
            let hint = signature.parameter_types.get(position)
            let value = try self.evaluate(expression, locals, depth + 1, hint)
            supplied.set(position, value)
        let name = member.value
        if receiver.kind == 'char':
            let character = char(try constant_text(receiver))
            return match name:
                'is_letter' => Ok(boolean_value(character.is_letter()))
                'is_digit' => Ok(boolean_value(character.is_digit()))
                'is_space' => Ok(boolean_value(character.is_space()))
                'lower' => Ok(string_value(character.lower()))
                'upper' => Ok(string_value(character.upper()))
                _ => Err(unsupported(member))
        let text = receiver.text
        if count == 0:
            if name == 'lines':
                let lines: list[ConstantValue] = []
                for line in text.lines():
                    lines.append(string_value(line))
                return Ok(ConstantValue(self.records.apply_type('list', ['string']), items=lines))
            return match name:
                'trim' => Ok(string_value(text.trim()))
                'trim_start' => Ok(string_value(text.trim_start()))
                'trim_end' => Ok(string_value(text.trim_end()))
                'upper' => Ok(string_value(text.upper()))
                'lower' => Ok(string_value(text.lower()))
                _ => Err(unsupported(member))
        let first = supplied.get(0) ?? ConstantValue('none')
        let second = supplied.get(1) ?? ConstantValue('none')
        let number = first.number
        if name == 'to_string' and floating_type(receiver.kind):
            if number < 0 or number > 100:
                return Err(constant_failure(`float.to_string: {number} is not from 0 to 100`))
            return Ok(string_value(receiver.real.to_string(decimals=number)))
        if name == 'slice':
            return Ok(string_value(count == 1 ? text.slice(number) : text.slice(number, second.number)))
        if name in ['repeat', 'pad_start', 'pad_end']:
            if number < 0:
                return Err(constant_failure(`string.{name}: {number} must not be negative`))
            let limit = name == 'repeat' and text.len() > 0 ? 1048576 // text.len() : 1048576
            if name == 'repeat' and text == '':
                return Ok(string_value(''))
            if number > limit:
                return Err(ConstantProblem { code: 'E0409', message: 'the value is larger than 1 MiB' })
            if name == 'repeat':
                return Ok(string_value(text.repeat(number)))
            let fill: char = count == 1 ? char(' ') : char(try constant_text(second))
            return Ok(string_value(name == 'pad_start' ? text.pad_start(number, fill) : text.pad_end(number, fill)))
        if name == 'replace' and first.kind == 'string' and second.kind == 'string' and first.text != '':
            if second.text.len() > first.text.len():
                let extra = second.text.len() - first.text.len()
                let occurrences = text.split(first.text).len() - 1
                if occurrences > (1048576 - text.len()) // extra:
                    return Err(ConstantProblem { code: 'E0409', message: 'the value is larger than 1 MiB' })
            return Ok(string_value(text.replace(first.text, second.text)))
        return self.string_method(text, member, first)
