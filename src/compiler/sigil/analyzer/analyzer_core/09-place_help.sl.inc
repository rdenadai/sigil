    # A tuple spread supplies several arguments but has a single call
    # site. Its children keep their own locations for expression errors.
    fn call_argument_site(self, call: Node, value: Node) -> Node:
        for argument in call.children:
            if argument.kind == 'SpreadExpression':
                let source = argument.children.get(0)
                if source.kind == 'TupleLiteral':
                    for item in source.children:
                        if item.token == value.token:
                            return argument
        return value

    fn argument_type_error(self, value: Node, signature: Signature, position: int64, wanted: string,
                           actual: string, parent_pool: bool = false) -> None:
        let name = signature.parameters.get(position).value
        let target = self.records.shown(wanted, source_types=true)
        let source = self.method_value_label(value, self.records.shown(actual, source_types=true).replace('@open', 'Unknown'))
        if self.records.base(actual).starts_with('fn:') and not callable_effects(actual).contains('Blocking'):
            let target_function = self.top_level_routine(value)
            if target_function is Signature and target_function.blocking:
                source := ''.join([source, ' & {Blocking}'])
        let message = (parent_pool ? `Super argument '{name}' type mismatch` :
                       `Argument {position + 1} expects {target}, got {source}`)
        let help = parent_pool ? '' : self.place_help(value, actual, wanted, `Pass a value of type {target}`)
        let note = self.union_conversion_note(wanted, actual, `Parameter '{name}' is declared as {target}`)
        self.error(value.token, 'E0307', message, note=note, help=help)

    # As in type_system/assignability.py, identify the first source
    # alternative that failed conversion, including a nested collection.
    fn union_conversion_note(self, target: string, source: string, note: string = '') -> string:
        if not source.contains('Union[') and not target.contains('Union['):
            return note
        let shape = self.records.base(source)
        if shape == 'Union':
            for member in self.records.arguments(source):
                if not self.records.accepts(target, member):
                    let failed = self.records.shown(member, source_types=true)
                    let union_name = self.records.shown(source, source_types=true)
                    let wanted = self.records.shown(target, source_types=true)
                    let detail = `{failed}, a member of {union_name}, does not convert to {wanted}`
                    return note == '' ? detail : `{note}. {detail}`
            return note
        if self.records.base(target) == 'Union':
            let name = self.records.shown(target, source_types=true)
            if not name.starts_with('Union['):
                let members: list[string] = []
                for member in self.records.arguments(target):
                    members.append(self.records.shown(member, source_types=true))
                let detail = `{name} is Union[{', '.join(members)}]`
                return note == '' ? detail : `{note}. {detail}`
        if self.records.base(target) == 'Option' and shape != 'Option':
            return self.union_conversion_note(self.records.arguments(target).get(0), source, note)
        if shape == self.records.base(target) and shape in ['list', 'set', 'map', 'tuple', 'tuple...', 'array', 'Option', 'Result']:
            let given = self.records.arguments(source)
            let required = self.records.arguments(target)
            if given.len() == required.len():
                for index in 0..given.len():
                    if not self.records.accepts(required.get(index), given.get(index)):
                        return self.union_conversion_note(required.get(index), given.get(index), note)
        return note

    fn place_help(self, value: Node, source: string, target: string, fallback: string) -> string:
        if not self.records.is_callable_kind(target) and self.method_value_reads.get(purity_site(value)) is string:
            return self.method_call_help(value)
        let tick = '`'
        let shown = self.records.shown(target, source_types=true)
        if source == 'none':
            return `Only an Option can be None: declare the place as Option[{shown}]`
        let inner = target
        loop self.records.base(inner) == 'Option':
            inner := self.records.arguments(inner).get(0)
        let family = self.records.base(source)
        let wanted = self.records.base(inner)
        let parts = self.records.arguments(source)
        if wanted == 'tuple...' and family == 'tuple' and parts.len() == 0:
            let tuple_name = self.records.shown(inner, source_types=true)
            return `A {tuple_name} has one element or more: use Option[{tuple_name}] and {tick}None{tick}, or a list`
        if (family == 'list' and wanted == 'array') or (family == 'array' and wanted == 'list'):
            if wanted == 'array' and value.kind != 'ListLiteral':
                let given = self.records.shown(source, source_types=true)
                return `A list has no fixed length. Declare the place as {given}, or write an array literal: {tick}![...]{tick}`
            if wanted == 'list' and value.kind != 'ArrayLiteral':
                return '`to_list(...)` copies the elements into a list, and returns a Result'
            let expected = self.records.arguments(inner)
            let element = refinement_storage(expected.get(0))
            if parts.get(0) == '@open' or self.records.accepts(element, parts.get(0)) or numeric_type(element) and numeric_type(parts.get(0)):
                if wanted == 'array' and expected.get(1) != '?' and string(value.children.len()) != expected.get(1):
                    return `Write an array literal with {expected.get(1)} elements: {tick}![...]{tick}`
                let elements = self.short_elements(value)
                if wanted == 'array':
                    return `Write {tick}![{elements}]{tick}: an array literal starts with {tick}!{tick}`
                return `Write {tick}[{elements}]{tick}: a list literal has no {tick}!{tick}`
        if family in ['Result', 'Option'] and parts.len() > 0 and (parts.get(0) == 'Unknown' or self.records.accepts(target, parts.get(0))):
            return self.unwrap_help(source)
        if family == 'Union':
            let required = self.records.base(target) == 'Union' ? self.records.arguments(target) : [target]
            for member in required:
                if not parts.contains(member):
                    return fallback
            return `Take the {shown} member out with {tick}match{tick} or an {tick}is {shown}{tick} test`
        return fallback

    fn short_elements(self, value: Node) -> string:
        if value.children.len() > 6:
            return '...'
        let values: list[string] = []
        for child in value.children:
            if child.kind not in ['IntegerLiteral', 'FloatLiteral', 'BooleanLiteral']:
                return '...'
            values.append(child.value)
        return ', '.join(values)

    fn cast_unwrap_help(self, source: string, target: string) -> string:
        let parts = self.records.arguments(source)
        return parts.len() > 0 and castable(parts.get(0), target) ? self.unwrap_help(source) : ''

    fn unwrap_help(self, source: string) -> string:
        return match self.records.base(source):
            'Result' => 'Take the value out with `try`, `catch` or `match`'
            'Option' => 'Give the value for None with `??`, or take the value out with `match`'
            _ => ''

    fn lambda_body_error(self, value: Node, inferred: string, output: string) -> None:
        let given = self.records.shown(inferred, source_types=true)
        let wanted = self.records.shown(output, source_types=true)
        self.error(value.token, 'E0300', `Cannot return {given} from lambda returning {wanted}`,
                   help=self.place_help(value, inferred, output, `Use a body of type {wanted}`))
