# `conftest.sl` (SEP-122): the providers, generators and sources that the tests of a folder and of
# the folders below it share. Only the attributes and the generators of tests see their names. A
# name that the test module declares or imports wins, then the nearest shared declaration.
import std.files.fs as fs
import std.files.path as path
from codegen_errors import CodegenError
from injection_nodes import unexported
from lexer_core import source_lines
from parser_ast import Node
from parser_decorators import attribute_wrapper
from source_unit import parse_source

const SHARED = 'conftest.sl'
const DECLARATIONS = ['ModuleDeclaration', 'ImportStatement', 'FunctionDeclaration', 'ExportDeclaration', 'Decorator',
                      'RecordDeclaration', 'EnumDeclaration', 'ClassDeclaration', 'ConstantDeclaration',
                      'ProtocolDeclaration', 'TypeAliasDeclaration', 'RefinementDeclaration', 'ExternDeclaration',
                      'ExternWrapper', 'EffectDeclaration', 'LiteralDeclaration']

# The exported functions of one shared file, and the name that imports it.
record SharedFile:
    module_name: string
    names: set[string]

fn declared_name(node: Node) -> string:
    let current = node
    loop attribute_wrapper(current.kind) or current.kind == 'ExportDeclaration' and current.value == 'declaration':
        current := current.children.get(current.children.len() - 1)
    return current.kind == 'FunctionDeclaration' ? current.value : ''

fn exports(nodes: list[Node], filename: string) -> Result[set[string], CodegenError]:
    let found: set[string] = {}
    let functions: set[string] = {}
    let listed: list[string] = []
    for node in nodes:
        let subject = node
        loop attribute_wrapper(subject.kind):
            subject := subject.children.get(subject.children.len() - 1)
        if subject.kind not in DECLARATIONS:
            let line = subject.token.line
            return Err(CodegenError { message: `{filename}:{line}: a conftest.sl holds only declarations` })
        if subject.kind == 'ExportDeclaration' and subject.value == 'names':
            for item in subject.children:
                listed.append(item.value)
        else:
            let name = declared_name(subject)
            if name != '':
                functions.add(name)
                if subject.kind == 'ExportDeclaration' or node.kind == 'Decorator' and exported_below(node):
                    found.add(name)
    for name in listed:
        if functions.contains(name):
            found.add(name)
    return Ok(found)

fn exported_below(node: Node) -> bool:
    let current = node
    loop attribute_wrapper(current.kind):
        current := current.children.get(current.children.len() - 1)
    return current.kind == 'ExportDeclaration'

# The shared files from the folder of the test up to the root, the nearest first.
fn shared_files(filename: string, root: string) -> Result[list[SharedFile], Error]:
    let found: list[SharedFile] = []
    let top = path.normalize(try path.absolute(root))
    let folder = path.parent(path.normalize(try path.absolute(filename)))
    loop:
        let relative = path.relative(folder, top) ?? ''
        if relative == '..' or relative.starts_with('../'):
            break
        let candidate = path.join(folder, SHARED)
        if fs.exists(candidate):
            let info = try fs.info(candidate, follow=false)
            if info.kind != 'file':
                return Err(CodegenError { message: `'{candidate}' is not a regular file` })
            let prefix = relative == '.' or relative == '' ? '' : `{relative.replace('/', '.')}.`
            let lines = source_lines(try fs.read_text(candidate))
            let nodes = try parse_source(lines, candidate)
            found.append(SharedFile { module_name: `{prefix}conftest`, names: try exports(nodes, candidate) })
        if folder == top:
            break
        folder := path.parent(folder)
    return Ok(found)

# The test declaration under the attributes that wrap it.
fn test_under(node: Node) -> Option[Node]:
    let current = node
    loop current.kind == 'Decorator':
        current := current.children.get(1)
    if current.kind == 'TestDeclaration':
        return current
    return None

fn alias(name: string) -> string:
    return `${name}`

# Renames in one expression what the shared files supply.
fn renamed(node: Node, shared: map[string, string], used: map[string, string]):
    if node.kind == 'Identifier' or node.kind == 'CallExpression':
        let source = shared.get(node.value, '')
        if source != '':
            used.set(node.value, source)
            node.value := alias(node.value)
    for child in node.children:
        renamed(child, shared, used)

fn share_attributes(node: Node, shared: map[string, string], used: map[string, string]):
    let current = node
    loop current.kind == 'Decorator':
        let attribute = current.children.get(0)
        for index in 0..attribute.children.len():
            let argument = attribute.children.get(index)
            if argument.kind == 'NamedArgument':
                renamed(argument.children.get(0), shared, used)
            else if argument.kind == 'Identifier' and shared.get(argument.value, '') != '':
                # `@inject(cart)` binds the parameter `cart` to the shared provider.
                let provider = Node('Identifier', argument.value, argument.token, [])
                renamed(provider, shared, used)
                attribute.children.set(index, Node('NamedArgument', argument.value, argument.token, [provider]))
        current := current.children.get(1)
    for index in 1..current.children.len():
        let part = current.children.get(index)
        for child in part.children:
            renamed(part.kind == 'TestGiven' ? child.children.get(0) : child, shared, used)

# The names that the module declares or imports.
fn own_names(nodes: list[Node]) -> set[string]:
    let names: set[string] = {}
    for node in nodes:
        let subject = unexported(node)
        loop attribute_wrapper(subject.kind):
            subject := unexported(subject.children.get(subject.children.len() - 1))
        if subject.kind == 'ImportStatement':
            for item in subject.children:
                names.add(item.children.len() == 0 ? item.value : item.children.get(0).value)
        else if subject.kind != 'TestDeclaration':
            names.add(subject.value)
    return names

# Adds to a module with tests the imports of the shared names that its attributes use.
export fn share_fixtures(nodes: list[Node], filename: string, root: string) -> Result[list[Node], Error]:
    let tests = false
    for node in nodes:
        tests := tests or test_under(node) is Node
    if not tests or path.name(filename) == SHARED:
        return Ok(nodes)
    let files = try shared_files(filename, root)
    if files.len() == 0:
        return Ok(nodes)
    let declared = own_names(nodes)
    let shared: map[string, string] = {}
    for file in files:
        for name in file.names:
            if not declared.contains(name) and shared.get(name, '') == '':
                shared.set(name, file.module_name)
    let used: map[string, string] = {}
    for node in nodes:
        if test_under(node) is Node:
            share_attributes(node, shared, used)
    let imports: map[string, list[Node]] = {}
    for name, module_name in used:
        let items = imports.get(module_name, [])
        let at = nodes.get(0).token
        items.append(Node('ImportedName', name, at, [Node('Identifier', alias(name), at, [])]))
        imports.set(module_name, items)
    let start: int64 = nodes.get(0).kind == 'ModuleDeclaration' ? 1 : 0
    for module_name, items in imports:
        nodes.insert(start, Node('ImportStatement', module_name, nodes.get(0).token, items))
    return Ok(nodes)
