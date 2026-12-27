import std.numbers.math as math
from analyzer_comptime_math import ConstantProblem, ConstantValue, boolean_value, constant_binary, constant_cast, constant_failure, constant_text, constant_unary, floating_value, string_value
from analyzer_scalars import fits_int32, fitting_decimal, floating_type, integer_literal, integer_type, type_name
from analyzer_symbols import Signature
from analyzer_records import RecordLayouts
from analyzer_text_literals import byte_literal_value
from source_text import decode_source_text
from parser_ast import Node

const MAX_DEPTH: int64 = 128
const MAX_STEPS: int64 = 50000

export fn constant_site(node: Node) -> string:
    return `{node.token.line}:{node.token.column}`

fn unknown_value(name: string) -> ConstantProblem:
    return ConstantProblem { message: `the value of '{name}' is not known at compile time` }

fn unsupported(node: Node) -> ConstantProblem:
    return ConstantProblem { message: `comptime evaluation does not support {node.kind} yet` }

fn step_limit() -> ConstantProblem:
    return ConstantProblem { code: 'E0409', message: 'comptime evaluation exceeded its step or recursion limit' }

fn effectful() -> ConstantProblem:
    return ConstantProblem { code: 'E0406', message: 'this comptime expression can perform an effect' }

class ConstantScope:
    pub values: map[string, ConstantValue]
    parent: Option[ConstantScope]
    pub writable: bool

    fn new(values: map[string, ConstantValue], parent: Option[ConstantScope] = None, writable: bool = true):
        self.values = values
        self.parent = parent
        self.writable = writable

    pub fn owner(self, name: string) -> Option[ConstantScope]:
        if self.values.contains(name):
            return self
        let outer = self.parent
        return outer is ConstantScope ? outer.owner(name) : None

    pub fn value(self, name: string) -> Option[ConstantValue]:
        let scope = self.owner(name)
        return scope is ConstantScope ? scope.values.get(name) : None

class ConstantControl:
    pub kind: string
    pub value: Option[ConstantValue]

    fn new(kind: string = '', value: Option[ConstantValue] = None):
        self.kind = kind
        self.value = value

record ConstantRange:
    first: int64
    last: int64
    step: int64
    kind: string
    inclusive: bool

export class ConstantEvaluator:
    functions: map[string, Signature]
    globals: map[string, ConstantValue]
    records: RecordLayouts
    math_aliases: set[string]
    steps: int64 = 0

    fn new(functions: map[string, Signature], globals: map[string, ConstantValue], records: RecordLayouts, math_aliases: set[string]):
        self.functions = functions
        self.globals = globals
        self.records = records
        self.math_aliases = math_aliases

    pub fn expression(self, node: Node, locals: map[string, ConstantValue], hint: string = '') -> Result[ConstantValue, ConstantProblem]:
        return self.evaluate(node, ConstantScope(locals, writable=false), 0, hint)

    fn evaluate(self, node: Node, locals: ConstantScope, depth: int64, hint: string = '') -> Result[ConstantValue, ConstantProblem]:
        self.steps += 1
        if self.steps > MAX_STEPS or depth > MAX_DEPTH:
            return Err(step_limit())
        if node.kind == 'IntegerLiteral':
            let value = integer_literal(node.value)
            if value is int64:
                return Ok(ConstantValue(fits_int32(value) ? 'int32' : 'int64', value))
            return Err(constant_failure('integer literal is out of range'))
        if node.kind in ['StringLiteral', 'TemplateText', 'CharLiteral']:
            return self.string_literal(node, hint)
        if node.kind == 'ByteLiteral':
            let number = byte_literal_value(node.value)
            return number is int64 ? Ok(ConstantValue('byte', number)) : Err(unsupported(node))
        if node.kind == 'NoneLiteral':
            return Ok(ConstantValue('none'))
        if node.kind == 'StringTemplate':
            return self.string_template(node, locals, depth + 1)
        if node.kind in ['ListLiteral', 'ArrayLiteral', 'TupleLiteral']:
            return self.sequence_literal(node, locals, depth + 1, hint)
        if node.kind == 'IndexExpression':
            return self.sequence_item(node, locals, depth + 1)
        if node.kind == 'FloatLiteral':
            return self.float_literal(node, hint)
        if node.kind == 'BooleanLiteral':
            return Ok(boolean_value(node.value.lower() == 'true'))
        if node.kind == 'Identifier':
            let value = locals.value(node.value)
            return value is ConstantValue ? Ok(value) : Err(unknown_value(node.value))
        if node.kind in ['Parenthesized', 'ComptimeExpression']:
            return self.evaluate(node.children.get(0), locals, depth + 1, hint)
        if node.kind == 'UnaryExpression':
            let value = try self.evaluate(node.children.get(0), locals, depth + 1, hint)
            return constant_unary(node.token.kind, value)
        if node.kind in ['BinaryExpression', 'LogicalExpression']:
            return self.binary_expression(node, locals, depth + 1, hint)
        if node.kind == 'TernaryExpression':
            let condition = try self.evaluate(node.children.get(0), locals, depth + 1)
            let branch = condition.number != 0 ? 1 : 2
            return self.evaluate(node.children.get(branch), locals, depth + 1, hint)
        if node.kind == 'CastExpression':
            let kind = type_name(node.value)
            let source = try self.evaluate(node.children.get(0), locals, depth + 1, kind)
            return constant_cast(kind, source)
        if node.kind == 'CallExpression':
            return self.function_call(node, locals, depth + 1)
        if node.kind in ['ClassMemberAccess', 'ReceiverMember']:
            return self.member_expression(node, locals, depth + 1)
        if node.kind in ['AwaitExpression', 'PerformExpression', 'HandleExpression']:
            return Err(effectful())
        return Err(unsupported(node))

    fn string_literal(self, node: Node, hint: string) -> Result[ConstantValue, ConstantProblem]:
        let text = decode_source_text(node.value)
        return match text:
            Ok(value) => self.decoded_text(node, hint, value)
            Err(problem) => Err(ConstantProblem { message: problem.message })

    fn decoded_text(self, node: Node, hint: string, value: string) -> Result[ConstantValue, ConstantProblem]:
        if node.kind == 'CharLiteral' or hint == 'char':
            if value.len() != 1:
                return Err(constant_failure('char literal must decode to one character'))
            return Ok(ConstantValue('char', int64(char(value))))
        return Ok(string_value(value))

    fn string_template(self, node: Node, locals: ConstantScope, depth: int64) -> Result[ConstantValue, ConstantProblem]:
        let pieces: list[string] = []
        let count: int64 = 0
        for child in node.children:
            let value = try self.evaluate(child, locals, depth)
            let text = try constant_text(value)
            count += text.len()
            if count > 1048576:
                return Err(ConstantProblem { code: 'E0409', message: 'the value is larger than 1 MiB' })
            pieces.append(text)
        return Ok(string_value(''.join(pieces)))

    fn sequence_literal(self, node: Node, locals: ConstantScope, depth: int64, hint: string) -> Result[ConstantValue, ConstantProblem]:
        let family = match node.kind:
            'ListLiteral' => 'list'
            'ArrayLiteral' => 'array'
            _ => 'tuple'
        let known = self.records.base(hint) == family ? self.records.arguments(hint) : []
        let items: list[ConstantValue] = []
        let item_types: list[string] = []
        let element = family != 'tuple' and known.len() > 0 ? known.get(0) : ''
        for index in 0..node.children.len():
            let child = node.children.get(index)
            let wanted = (family == 'tuple' and index < known.len() ? known.get(index) : element)
            let value = try self.evaluate(child, locals, depth, wanted)
            let item = wanted == '' ? value : try constant_cast(wanted, value)
            items.append(item)
            item_types.append(item.kind)
            if family != 'tuple':
                element := item.kind
        if family != 'tuple' and element == '':
            return Err(unsupported(node))
        let parts = (family == 'tuple' ? item_types :
                     family == 'array' ? [element, items.len().to_string()] : [element])
        let kind = self.records.apply_type(family, parts)
        return Ok(ConstantValue(kind, items=items))

    fn sequence_item(self, node: Node, locals: ConstantScope, depth: int64) -> Result[ConstantValue, ConstantProblem]:
        let value = try self.evaluate(node.children.get(0), locals, depth)
        let number = try self.evaluate(node.children.get(1), locals, depth)
        let position = number.number
        if value.kind == 'string':
            if position < 0 or position >= value.text.len():
                return Err(constant_failure('string index is out of bounds'))
            let character = char(value.text.slice(position, position + 1))
            return Ok(ConstantValue('char', int64(character)))
        if self.records.base(value.kind) not in ['list', 'array', 'tuple']:
            return Err(unsupported(node))
        if position < 0 or position >= value.items.len():
            return Err(constant_failure('collection index is out of bounds'))
        return Ok(value.items.get(position))

    fn module_math(self, member: Node, locals: ConstantScope, depth: int64) -> Result[ConstantValue, ConstantProblem]:
        if member.kind != 'CallExpression':
            return match member.value:
                'PI' => floating_value('float64', math.PI)
                'TAU' => floating_value('float64', math.TAU)
                'E' => floating_value('float64', math.E)
                _ => Err(unsupported(member))
        if member.children.len() != 1:
            return Err(unsupported(member))
        let input = try self.evaluate(member.children.get(0), locals, depth, 'float64')
        let number = (try constant_cast('float64', input)).real
        return match member.value:
            'sin' => floating_value('float64', math.sin(number))
            'cos' => floating_value('float64', math.cos(number))
            'sqrt' => floating_value('float64', math.sqrt(number))
            'exp' => floating_value('float64', math.exp(number))
            'log' => floating_value('float64', math.log(number))
            'floor' => floating_value('float64', math.floor(number))
            'ceil' => floating_value('float64', math.ceil(number))
            'trunc' => floating_value('float64', math.trunc(number))
            'round' => floating_value('float64', math.round(number))
            _ => Err(unsupported(member))

    fn member_expression(self, node: Node, locals: ConstantScope, depth: int64) -> Result[ConstantValue, ConstantProblem]:
        if node.kind == 'ReceiverMember' and node.children.len() == 2:
            let receiver = try self.evaluate(node.children.get(0), locals, depth)
            return self.member_call(receiver, node.children.get(1), locals, depth, true)
        if node.children.len() != 1:
            return Err(unsupported(node))
        let member = node.children.get(0)
        let owner = locals.owner(node.value)
        if owner is not ConstantScope:
            return self.math_aliases.contains(node.value) ? self.module_math(member, locals, depth) :
                Err(unknown_value(node.value))
        let value = owner.value(node.value)
        if value is not ConstantValue:
            return Err(unknown_value(node.value))
        return self.member_call(value, member, locals, depth, owner.writable)

    fn member_call(self, receiver: ConstantValue, member: Node, locals: ConstantScope, depth: int64,
                   writable: bool) -> Result[ConstantValue, ConstantProblem]:
        if member.kind != 'CallExpression':
            return Err(unsupported(member))
        let family = self.records.base(receiver.kind)
        let count = member.children.len()
        if member.value == 'len' and count == 0:
            let length = receiver.kind == 'string' ? receiver.text.len() : receiver.items.len()
            return Ok(ConstantValue('int64', length))
        if receiver.kind == 'string' and count == 1:
            let argument = try self.evaluate(member.children.get(0), locals, depth)
            return self.string_method(receiver.text, member, argument)
        if family in ['list', 'array', 'tuple'] and member.value == 'get' and count == 1:
            let index = try self.evaluate(member.children.get(0), locals, depth)
            if index.number < 0 or index.number >= receiver.items.len():
                return Err(constant_failure('collection index is out of bounds'))
            return Ok(receiver.items.get(index.number))
        if family == 'list' and member.value == 'append' and count == 1:
            if not writable:
                return Err(effectful())
            let element = self.records.arguments(receiver.kind).get(0)
            let value = try self.evaluate(member.children.get(0), locals, depth, element)
            receiver.items.append(try constant_cast(element, value))
            return Ok(ConstantValue('none'))
        return Err(unsupported(member))

    fn string_method(self, receiver: string, member: Node, argument: ConstantValue) -> Result[ConstantValue, ConstantProblem]:
        if member.value == 'join' and self.records.base(argument.kind) in ['list', 'array', 'tuple']:
            let pieces: list[string] = []
            let count: int64 = 0
            for item in argument.items:
                if item.kind != 'string':
                    return Err(unsupported(member))
                count += item.text.len() + (pieces.len() == 0 ? 0 : receiver.len())
                if count > 1048576:
                    return Err(ConstantProblem { code: 'E0409', message: 'the value is larger than 1 MiB' })
                pieces.append(item.text)
            return Ok(string_value(receiver.join(pieces)))
        if argument.kind != 'string':
            return Err(unsupported(member))
        if member.value == 'split' and argument.text != '':
            let items: list[ConstantValue] = []
            for piece in receiver.split(argument.text):
                items.append(string_value(piece))
            return Ok(ConstantValue(self.records.apply_type('list', ['string']), items=items))
        return match member.value:
            'starts_with' => Ok(boolean_value(receiver.starts_with(argument.text)))
            'ends_with' => Ok(boolean_value(receiver.ends_with(argument.text)))
            'contains' => Ok(boolean_value(receiver.contains(argument.text)))
            _ => Err(unsupported(member))

    fn float_literal(self, node: Node, hint: string) -> Result[ConstantValue, ConstantProblem]:
        let text = node.value.replace('_', '')
        let kind = hint == 'float64' or not fitting_decimal(text, 'float32') ? 'float64' : 'float32'
        return match float64.parse(text):
            Ok(value) => floating_value(kind, value)
            Err(_) => fitting_decimal(text, 'float64') ? floating_value(kind, 0.0) :
                Err(constant_failure('float literal is out of range'))

    fn literal_arithmetic(self, node: Node) -> bool:
        if node.kind in ['IntegerLiteral', 'FloatLiteral']:
            return true
        if node.kind == 'Parenthesized' or node.kind == 'UnaryExpression' and node.token.kind in ['+', '-']:
            return self.literal_arithmetic(node.children.get(0))
        return (node.kind == 'BinaryExpression' and node.token.kind in ['+', '-', '*', '/', '//', '%', '**'] and
                self.literal_arithmetic(node.children.get(0)) and self.literal_arithmetic(node.children.get(1)))

    fn binary_expression(self, node: Node, locals: ConstantScope, depth: int64, hint: string) -> Result[ConstantValue, ConstantProblem]:
        let wide = hint == 'float64' and self.literal_arithmetic(node) ? hint : ''
        let left = try self.evaluate(node.children.get(0), locals, depth, wide)
        let operator = node.token.kind
        if operator == 'AND' and left.number == 0:
            return Ok(boolean_value(false))
        if operator == 'OR' and left.number != 0:
            return Ok(boolean_value(true))
        let right = try self.evaluate(node.children.get(1), locals, depth, wide)
        if operator in ['AND', 'OR']:
            return Ok(boolean_value(right.number != 0))
        return constant_binary(operator, left, right, wide)

    fn function_call(self, node: Node, caller: ConstantScope, depth: int64) -> Result[ConstantValue, ConstantProblem]:
        if node.value == 'len' and node.children.len() == 1 and not self.functions.contains('len'):
            let value = try self.evaluate(node.children.get(0), caller, depth)
            let count = value.kind == 'string' ? value.text.len() : value.items.len()
            return Ok(ConstantValue('int64', count))
        let signature = self.functions.get(node.value)
        if signature is not Signature:
            if node.value in ['print', 'input', 'read_line']:
                return Err(effectful())
            return Err(ConstantProblem { message: `cannot evaluate '{node.value}' at compile time` })
        if signature.c_import_name != '':
            return Err(ConstantProblem { message: `comptime cannot call '{node.value}', because the compiler does not have the C function` })
        if signature.asynchronous or signature.blocking or signature.effects.len() != 0:
            return Err(effectful())
        if signature.generics.names.len() > 0 or signature.parameters.len() != node.children.len():
            return Err(unsupported(node))
        let locals = ConstantScope({}, ConstantScope(self.globals, writable=false))
        for index in 0..signature.parameters.len():
            let parameter = signature.parameters.get(index)
            let kind = signature.parameter_types.get(index)
            let argument = try self.evaluate(node.children.get(index), caller, depth, kind)
            locals.values.set(parameter.value, try constant_cast(kind, argument))
        let control = try self.block(signature.body, locals, depth, signature.return_type)
        let result = control.value
        if control.kind == 'return' and result is ConstantValue:
            return constant_cast(signature.return_type, result)
        return Err(ConstantProblem { code: 'E0407', message: `cannot embed the result of '{node.value}' in this comptime expression` })

    fn branch_statement(self, node: Node, locals: ConstantScope, depth: int64, hint: string) -> Result[ConstantControl, ConstantProblem]:
        for branch in node.children:
            if branch.kind == 'ElseStatement':
                return self.block(branch.children, ConstantScope({}, locals), depth + 1, hint)
            let condition = try self.evaluate(branch.children.get(0), locals, depth + 1)
            if condition.number != 0:
                return self.block(branch.children.get(1).children, ConstantScope({}, locals), depth + 1, hint)
        return Ok(ConstantControl())

    fn store_local(self, node: Node, locals: ConstantScope, depth: int64) -> Result[None, ConstantProblem]:
        let size = node.children.len()
        if size == 0 or node.children.get(size - 1).kind == 'TypeAnnotation':
            return Err(unsupported(node))
        let kind = ''
        if size == 2:
            kind := match self.records.annotation(node.children.get(0)):
                Ok(written) => written
                Err(_) => ''
            if kind == '':
                return Err(unsupported(node))
        let value = try self.evaluate(node.children.get(size - 1), locals, depth, kind)
        locals.values.set(node.value, kind == '' ? value : try constant_cast(kind, value))
        return Ok(None)

    fn assign_local(self, node: Node, locals: ConstantScope, depth: int64) -> Result[None, ConstantProblem]:
        let target = node.children.get(0)
        if target.kind != 'Identifier':
            return Err(unsupported(node))
        let scope = locals.owner(target.value)
        if scope is not ConstantScope or not scope.writable:
            return Err(ConstantProblem { code: 'E0406', message: `comptime cannot change '{target.value}' outside the called function` })
        let before = scope.value(target.value)
        if before is not ConstantValue:
            return Err(unknown_value(target.value))
        let right = try self.evaluate(node.children.get(1), locals, depth)
        let operator = node.token.kind
        let changed = (operator in ['=', ':='] ? right :
            try constant_binary(operator.slice(0, operator.len() - 1), before, right))
        scope.values.set(target.value, try constant_cast(before.kind, changed))
        return Ok(None)

    fn loop_statement(self, node: Node, locals: ConstantScope, depth: int64, hint: string) -> Result[ConstantControl, ConstantProblem]:
        let condition = node.children.get(0).children
        let body = node.children.get(1).children
        loop self.steps < MAX_STEPS and depth < MAX_DEPTH:
            self.steps += 1
            if condition.len() > 0:
                let test = try self.evaluate(condition.get(0), locals, depth)
                if test.number == 0:
                    return Ok(ConstantControl())
            let control = try self.block(body, ConstantScope({}, locals), depth, hint)
            if control.kind == 'return':
                return Ok(control)
            if control.kind == 'break':
                return Ok(ConstantControl())
        return Err(step_limit())

    fn range_bounds(self, node: Node, locals: ConstantScope, depth: int64) -> Result[ConstantRange, ConstantProblem]:
        let inline_range = node.kind == 'RangeExpression'
        let called = node.kind == 'CallExpression' and node.value == 'range' and not self.functions.contains('range')
        let count = node.children.len()
        if (not inline_range and not called) or count < 1 or count > 3:
            return Err(unsupported(node))
        let first = (count == 1 ? ConstantValue('int32', 0) :
            try self.evaluate(node.children.get(0), locals, depth))
        let last = try self.evaluate(node.children.get(count == 1 ? 0 : 1), locals, depth)
        let step: int64 = inline_range and first.number > last.number ? -1 : 1
        if count == 3:
            let written = try self.evaluate(node.children.get(2), locals, depth)
            step := written.number
        if step == 0:
            return Err(constant_failure('zero step'))
        let kind = first.kind == 'int64' or last.kind == 'int64' ? 'int64' : 'int32'
        return Ok(ConstantRange { first: first.number, last: last.number, step: step, kind: kind,
                                  inclusive: inline_range and node.value == '..=' })

    fn for_statement(self, node: Node, locals: ConstantScope, depth: int64, hint: string) -> Result[ConstantControl, ConstantProblem]:
        let bindings = node.children.get(0).children
        if bindings.len() != 1 or bindings.get(0).kind != 'IdentifierPattern':
            return Err(unsupported(node))
        let bounds = try self.range_bounds(node.children.get(1), locals, depth)
        let body = node.children.get(2).children
        let name = bindings.get(0).value
        let next = bounds.first
        loop self.steps < MAX_STEPS and depth < MAX_DEPTH:
            self.steps += 1
            let done = bounds.step > 0 ? next > bounds.last : next < bounds.last
            if done or not bounds.inclusive and next == bounds.last:
                return Ok(ConstantControl())
            let iteration = ConstantScope({}, locals)
            iteration.values.set(name, ConstantValue(bounds.kind, next))
            let control = try self.block(body, iteration, depth, hint)
            if control.kind == 'return':
                return Ok(control)
            if control.kind == 'break' or next == bounds.last:
                return Ok(ConstantControl())
            if ((bounds.step > 0 and next > int64.highest() - bounds.step) or
                (bounds.step < 0 and next < int64.lowest() - bounds.step)):
                return Ok(ConstantControl())
            next += bounds.step
        return Err(step_limit())

    fn block(self, body: list[Node], locals: ConstantScope, depth: int64, hint: string = '') -> Result[ConstantControl, ConstantProblem]:
        for statement in body:
            self.steps += 1
            if self.steps > MAX_STEPS or depth > MAX_DEPTH:
                return Err(step_limit())
            if statement.kind == 'ReturnStatement' and statement.children.len() == 1:
                let value = try self.evaluate(statement.children.get(0), locals, depth + 1, hint)
                return Ok(ConstantControl('return', value))
            if statement.kind in ['BreakStatement', 'ContinueStatement']:
                return Ok(ConstantControl(statement.token.kind.lower()))
            if statement.kind in ['VariableDeclaration', 'ConstantDeclaration']:
                try self.store_local(statement, locals, depth + 1)
            else if statement.kind == 'AssignmentExpression':
                try self.assign_local(statement, locals, depth + 1)
            else if statement.kind == 'ConditionalStatement':
                let control = try self.branch_statement(statement, locals, depth + 1, hint)
                if control.kind != '':
                    return Ok(control)
            else if statement.kind == 'LoopStatement':
                let control = try self.loop_statement(statement, locals, depth + 1, hint)
                if control.kind != '':
                    return Ok(control)
            else if statement.kind == 'ForStatement':
                let control = try self.for_statement(statement, locals, depth + 1, hint)
                if control.kind != '':
                    return Ok(control)
            else if statement.kind == 'AssertStatement':
                let condition = try self.evaluate(statement.children.get(0), locals, depth + 1)
                if condition.number == 0:
                    return Err(constant_failure('assertion failed'))
            else if statement.kind in ['CallExpression', 'ClassMemberAccess', 'ReceiverMember']:
                let _ = try self.evaluate(statement, locals, depth + 1)
            else:
                return Err(unsupported(statement))
        return Ok(ConstantControl())
