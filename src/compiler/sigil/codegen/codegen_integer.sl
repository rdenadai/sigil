import std.formats.encoding as encoding
from analyzer_scalars import integer_literal
from analyzer_symbols import Annotation, Signature
from codegen_errors import CodegenError, unsupported
from lexer_core import Token
from parser_ast import Node

const PAIR = '{ i32, i1 }'

fn symbol(name: string) -> string:
    return name == 'main' ? '@main' : `@sigil_{encoding.hex(encoding.utf8(name))}`

fn key(kind: string, token: Token, value: string) -> string:
    return `{kind}:{token.line}:{token.column}:{token.end_column}:{value}`

record LoopLabels:
    entry: string
    exit: string

class IntegerFunction:
    lines: list[string] = []
    allocations: list[string] = []
    loops: list[LoopLabels] = []
    values: map[string, string] = {}
    kinds: map[string, string]
    signatures: map[string, Signature]
    cursor: int64 = 0

    fn new(kinds: map[string, string], signatures: map[string, Signature]):
        self.kinds = kinds
        self.signatures = signatures

    fn next_label(self) -> string:
        self.cursor += 1
        return self.cursor.to_string()

    fn output(self, instruction: string) -> string:
        let result = `%v{self.next_label()}`
        self.lines.append(`    {result} = {instruction}`)
        return result

    fn checked(self, operation: string, left: string, right: string, token: Token) -> string:
        let pair = self.output(`call {PAIR} @llvm.{operation}.with.overflow.i32(i32 {left}, i32 {right})`)
        let value = self.output(`extractvalue {PAIR} {pair}, 0`)
        let overflow = self.output(`extractvalue {PAIR} {pair}, 1`)
        let label = self.cursor.to_string()
        let place = (token.line << 32) | token.column
        self.lines.append(`    br i1 {overflow}, label %overflow{label}, label %continue{label}`)
        self.lines.append(`overflow{label}:`)
        self.lines.append(`    call void @sigil_trap_report(ptr @.integer_overflow, ptr @.source_file, i64 {place})`)
        self.lines.append('    call void @sigil_stop(i32 -2)')
        self.lines.append('    unreachable')
        self.lines.append(`continue{label}:`)
        return value

    fn expression(self, node: Node) -> Result[string, CodegenError]:
        let kind = self.kinds.get(key(node.kind, node.token, node.value), '')
        if kind != 'int32':
            return Err(unsupported(node))
        if node.kind == 'IntegerLiteral':
            let spelling = integer_literal(node.value)
            return spelling is int64 ? Ok(spelling.to_string()) : Err(unsupported(node))
        if node.kind == 'Parenthesized':
            return self.expression(node.children.get(0))
        if node.kind == 'Identifier':
            let value = self.values.get(node.value)
            return value is string ? Ok(self.output(`load i32, ptr {value}`)) : Err(unsupported(node))
        if node.kind == 'CallExpression':
            return self.call(node)
        if node.kind == 'BinaryExpression':
            let operation = match node.token.kind:
                '+' => 'sadd'
                '-' => 'ssub'
                '*' => 'smul'
                _ => ''
            if operation == '':
                return Err(unsupported(node))
            let left = try self.expression(node.children.get(0))
            let right = try self.expression(node.children.get(1))
            return Ok(self.checked(operation, left, right, node.token))
        return Err(unsupported(node))

    fn call(self, node: Node) -> Result[string, CodegenError]:
        let target = self.signatures.get(node.value)
        if target is not Signature or target.parameter_types.len() != node.children.len():
            return Err(unsupported(node))
        let arguments: list[string] = []
        for part in node.children:
            let value = try self.expression(part)
            arguments.append(`i32 {value}`)
        return Ok(self.output(`call i32 {symbol(target.name)}({', '.join(arguments)})`))

    fn condition(self, node: Node) -> Result[string, CodegenError]:
        if node.kind == 'BooleanLiteral':
            return Ok(node.value.lower())
        if node.kind == 'Parenthesized':
            return self.condition(node.children.get(0))
        if node.kind in ['BinaryExpression', 'LogicalExpression'] and node.children.len() == 2:
            let predicate = match node.token.kind:
                '==' => 'eq'
                '!=' => 'ne'
                '<' => 'slt'
                '<=' => 'sle'
                '>' => 'sgt'
                '>=' => 'sge'
                _ => ''
            if predicate != '':
                let left = try self.expression(node.children.get(0))
                let right = try self.expression(node.children.get(1))
                return Ok(self.output(`icmp {predicate} i32 {left}, {right}`))
        return Err(unsupported(node))

    fn bind(self, name: string, value: string) -> None:
        let slot = `%local{self.next_label()}`
        self.allocations.append(`    {slot} = alloca i32`)
        self.lines.append(`    store i32 {value}, ptr {slot}`)
        self.values.set(name, slot)

    fn block(self, nodes: list[Node], scoped: bool = true) -> Result[bool, CodegenError]:
        let before = self.values
        if scoped:
            self.values := {}
            for name, slot in before:
                self.values.set(name, slot)
        let finished = false
        for node in nodes:
            if finished:
                break
            finished := try self.statement(node)
        if scoped:
            self.values := before
        return Ok(finished)

    fn conditional(self, node: Node) -> Result[bool, CodegenError]:
        let group = self.next_label()
        let merge = `join{group}`
        let continues = false
        let ends_with_else = false
        for index in 0..node.children.len():
            let branch = node.children.get(index)
            let otherwise = branch.kind == 'ElseStatement'
            let more = index + 1 < node.children.len()
            let fallthrough = more ? `test{group}.{index + 1}` : merge
            ends_with_else := otherwise
            if not otherwise:
                let condition = try self.condition(branch.children.get(0))
                let entered = `branch{group}.{index}`
                self.lines.append(`    br i1 {condition}, label %{entered}, label %{fallthrough}`)
                self.lines.append(`{entered}:`)
            let statements = otherwise ? branch.children : branch.children.get(1).children
            if not (try self.block(statements)):
                self.lines.append(`    br label %{merge}`)
                continues := true
            if more:
                self.lines.append(`{fallthrough}:`)
        if not ends_with_else or continues:
            self.lines.append(`{merge}:`)
            return Ok(false)
        return Ok(true)

    fn loop_statement(self, node: Node) -> Result[bool, CodegenError]:
        let group = self.next_label()
        let condition = node.children.get(0).children
        let labels = LoopLabels { entry: `loop{group}`, exit: `exit{group}` }
        let body = `body{group}`
        self.lines.append(`    br label %{labels.entry}`)
        self.lines.append(`{labels.entry}:`)
        let decision = condition.len() == 0 ? 'true' : try self.condition(condition.get(0))
        self.lines.append(`    br i1 {decision}, label %{body}, label %{labels.exit}`)
        self.lines.append(`{body}:`)
        self.loops.append(labels)
        let finished = try self.block(node.children.get(1).children)
        let _ = self.loops.pop()
        if not finished:
            self.lines.append(`    br label %{labels.entry}`)
        self.lines.append(`{labels.exit}:`)
        return Ok(false)

    fn statement(self, node: Node) -> Result[bool, CodegenError]:
        if node.kind == 'ReturnStatement' and node.children.len() == 1:
            let value = try self.expression(node.children.get(0))
            self.lines.append(`    ret i32 {value}`)
            return Ok(true)
        if node.kind in ['VariableDeclaration', 'ConstantDeclaration'] and node.children.len() > 0:
            let first = node.children.get(0)
            if first.kind == 'TypeAnnotation' and node.children.len() < 2:
                return Err(unsupported(node))
            let value = try self.expression(node.children.get(first.kind == 'TypeAnnotation' ? 1 : 0))
            self.bind(node.value, value)
            return Ok(false)
        if node.kind == 'ConditionalStatement':
            return self.conditional(node)
        if node.kind == 'LoopStatement':
            return self.loop_statement(node)
        if node.kind in ['BreakStatement', 'ContinueStatement'] and self.loops.len() > 0:
            let labels = self.loops.get(self.loops.len() - 1)
            let target = node.kind == 'BreakStatement' ? labels.exit : labels.entry
            self.lines.append(`    br label %{target}`)
            return Ok(true)
        if node.kind == 'AssignmentExpression' and node.children.get(0).kind == 'Identifier':
            let slot = self.values.get(node.children.get(0).value)
            if slot is not string or node.token.kind not in ['=', ':=']:
                return Err(unsupported(node))
            let value = try self.expression(node.children.get(1))
            self.lines.append(`    store i32 {value}, ptr {slot}`)
            return Ok(false)
        if node.kind == 'CallExpression' and node.value == 'print' and self.signatures.get('print') is None:
            if node.children.len() != 1:
                return Err(unsupported(node))
            let value = try self.expression(node.children.get(0))
            self.lines.append(`    call void @sigil_print_i32(i32 {value})`)
            return Ok(false)
        return Err(unsupported(node))

    pub fn lower(self, signature: Signature) -> Result[list[string], CodegenError]:
        let parameters: list[string] = []
        for index in 0..signature.parameters.len():
            let name = `%p{index}`
            parameters.append(`i32 {name}`)
            self.bind(signature.parameters.get(index).value, name)
        let returned = try self.block(signature.body, scoped=false)
        if not returned:
            if signature.name != 'main' or signature.return_type != 'none':
                return Err(CodegenError { message: `Native codegen cannot return from {signature.name}` })
            self.lines.append('    ret i32 0')
        let instructions = [`define i32 {symbol(signature.name)}({', '.join(parameters)}) \{`, 'entry:']
        for allocation in self.allocations:
            instructions.append(allocation)
        for instruction in self.lines:
            instructions.append(instruction)
        instructions.append('}')
        return Ok(instructions)
fn global_text(name: string, value: string) -> string:
    let hex = encoding.hex(encoding.utf8(value))
    let bytes: list[string] = []
    let index: int64 = 0
    loop index < hex.len():
        bytes.append(''.join(['\\', hex.slice(index, index + 2)]))
        index += 2
    let length = hex.len() // 2 + 1
    bytes.append('\\00')
    let spelling = ''.join(bytes)
    return `@{name} = private unnamed_addr constant [{length} x i8] c"{spelling}"`

export fn emit_integer_ir(nodes: list[Node], annotations: list[Annotation], signatures: list[Signature],
                          filename: string) -> Result[string, CodegenError]:
    let kinds: map[string, string] = {}
    for annotation in annotations:
        kinds.set(key(annotation.kind, annotation.token, annotation.value), annotation.inferred)
    let functions: map[string, Signature] = {}
    for signature in signatures:
        if (signature.effects.len() != 0 or signature.blocking or signature.asynchronous or
            signature.generics.names.len() != 0 or signature.c_import_name != '' or
            (signature.return_type != 'int32' and not (signature.name == 'main' and signature.return_type == 'none'))):
            return Err(CodegenError { message: `Native codegen has no lowering for signature of {signature.name}` })
        for parameter in signature.parameter_types:
            if parameter != 'int32':
                return Err(CodegenError { message: `Native codegen cannot lower parameter type {parameter}` })
        functions.set(signature.name, signature)
    if functions.get('main') is None:
        return Err(CodegenError { message: 'Native codegen requires a main function' })
    let sections = [global_text('.integer_overflow', 'integer overflow'), global_text('.source_file', filename),
                    'declare void @sigil_trap_report(ptr, ptr, i64)', 'declare void @sigil_stop(i32)',
                    'declare void @sigil_print_i32(i32)']
    for operator in ['sadd', 'ssub', 'smul']:
        sections.append(`declare {PAIR} @llvm.{operator}.with.overflow.i32(i32, i32)`)
    for node in nodes:
        if node.kind not in ['FunctionDeclaration', 'MainDeclaration']:
            return Err(unsupported(node))
        let signature = functions.get(node.value)
        if signature is not Signature:
            return Err(unsupported(node))
        let lowered = try IntegerFunction(kinds, functions).lower(signature)
        for line in lowered:
            sections.append(line)
    sections.append('')
    return Ok('\n'.join(sections))
