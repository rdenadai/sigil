# Leave out the functions, classes and methods of the standard modules that a program cannot reach, as
# src/unused_std.py does for the Python compiler. That file says what keeps a declaration. This one works on the syntax
# trees of the parser, after every module is loaded and before any of them is analyzed.
import std.formats.regex as regex
from std.formats.regex import Regex
from parser_ast import Node
from parser_decorators import attribute_wrapper

const JSON_MODULE = 'std.formats.json'
const SQLITE_MODULE = 'std.data.sqlite'
const SETTINGS_MODULE = 'std.system.settings'
const SERVER_MODULE = 'std.network.http.server'
# The operations of a matrix find the functions of this module without a name in the source.
const WHOLE_MODULE = 'std.numbers.matrix'
const BUILT_IN = ['list', 'map', 'set', 'string']
# The methods that the compiler calls when the source has another name, or none.
const UNNAMED = ['new', 'get_or', 'iter_keys', 'ranked', 'sigil_rows_list', 'sigil_rows_map', 'sigil_rows_array', 'sigil_rows_cursor']

# The protocols that `@derive` writes, with their methods, and the module with the functions that this code calls.
fn derived_module(name: string) -> string:
    if name in ['from_json', 'to_json', 'FromJson', 'ToJson']:
        return JSON_MODULE
    if name in ['from_row', 'FromRow']:
        return SQLITE_MODULE
    if name in ['from_settings', 'Settings']:
        return SETTINGS_MODULE
    return ''

export class SyntaxModule:
    pub name: string
    pub body: list[Node]

    pub fn new(name: string, body: list[Node]):
        self.name = name
        self.body = body

# What a statement can see of a module: names by the names that they have here, all of them behind `prefix`, or, when
# both are empty, all of them as they are.
class Visible:
    pub source: string
    pub prefix: string
    pub names: map[string, string]

    fn new(source: string, prefix: string = '', names: map[string, string] = {}):
        self.source = source
        self.prefix = prefix
        self.names = names

    fn named(self, words: set[string]) -> set[string]:
        let found: set[string] = {}
        for word in words:
            if self.prefix != '':
                if word.starts_with(self.prefix):
                    found.add(word.slice(self.prefix.len(), word.len()))
            else if self.names.len() > 0:
                let original = self.names.get(word, '')
                if original != '':
                    found.add(original)
            else:
                found.add(word)
        return found

class Work:
    pub imports: list[Visible]
    pub words: set[string]

    fn new(imports: list[Visible], words: set[string]):
        self.imports = imports
        self.words = words

fn has_names(node: Node) -> bool:
    return node.children.len() > 0 and node.children.get(0).kind == 'ImportedName'

fn imported(node: Node) -> Visible:
    let part = node.value
    if not has_names(node):
        let parts = part.split('.')
        let alias = node.children.len() > 0 ? node.children.get(0).value : parts.get(parts.len() - 1)
        return Visible(part, prefix=`{alias}.`)
    let names: map[string, string] = {}
    for child in node.children:
        let alias = child.children.len() > 0 ? child.children.get(0).value : child.value
        names.set(alias, child.value)
    return Visible(part, names=names)

fn wrapper(node: Node) -> bool:
    return attribute_wrapper(node.kind) or (node.kind == 'ExportDeclaration' and node.value == 'declaration')

# The declaration under `export` and decorators, which hold it as their last child.
fn declaration_of(node: Node) -> Node:
    let subject = node
    loop wrapper(subject):
        subject := subject.children.get(subject.children.len() - 1)
    return subject

fn exported(node: Node) -> bool:
    let subject = node
    loop wrapper(subject):
        if subject.kind == 'ExportDeclaration':
            return true
        subject := subject.children.get(subject.children.len() - 1)
    return false

fn method_of(member: Node) -> Option[Node]:
    if member.kind == 'ClassMethod':
        return member
    if member.kind == 'FinishingMethod':
        return member.children.get(0)
    return None

# A class with only the methods at these places among its members.
fn with_methods(statement: Node, kept: set[int64]) -> Node:
    if wrapper(statement):
        let children: list[Node] = []
        for index in 0..statement.children.len():
            let child = statement.children.get(index)
            children.append(index == statement.children.len() - 1 ? with_methods(child, kept) : child)
        return Node(statement.kind, statement.value, statement.token, children)
    let members: list[Node] = []
    for index in 0..statement.children.len():
        let member = statement.children.get(index)
        if method_of(member) is None or kept.contains(index):
            members.append(member)
    return Node(statement.kind, statement.value, statement.token, members)

fn built_in_annotation(node: Node) -> bool:
    return node.children.len() > 0 and node.children.get(0).kind == 'TypeAnnotation' and node.children.get(0).value in BUILT_IN

# The parameters and the variables of a function that hold values of the types of the language.
fn built_in_variables(routine: Node) -> set[string]:
    let typed: set[string] = {}
    let others: set[string] = {}
    let pending: list[Node] = [routine]
    loop pending.len() > 0:
        let node = pending.get(pending.len() - 1)
        let _ = pending.pop()
        if node.kind == 'Parameter' or node.kind == 'VariableDeclaration':
            if built_in_annotation(node):
                typed.add(node.value)
            else:
                others.add(node.value)
        for child in node.children:
            pending.append(child)
    let found: set[string] = {}
    for name in typed:
        if not others.contains(name):
            found.add(name)
    return found

class Words:
    pattern: Regex
    found: set[string] = {}
    built_in: set[string]

    fn new(pattern: Regex, built_in: set[string]):
        self.pattern = pattern
        self.built_in = built_in

    fn text(self, value: string):
        if value == '':
            return
        let matches = self.pattern.find_all(value)
        if matches.len() == 1 and matches.get(0).start() == 0 and matches.get(0).end() == value.len():
            self.found.add(value)
            return
        let before = ''
        let before_end: int64 = -1
        for found in matches:
            let word = found.text()
            let start = found.start()
            self.found.add(word)
            if start > 0 and value.slice(start - 1, start) == '.':
                self.found.add(`.{word}`)
                if start == before_end + 1:
                    self.found.add(`{before}.{word}`)
            before := word
            before_end := found.end()

    # A member b of a is there as `.b` and `a.b`, because no routine of a module has its name behind another one, but
    # for that of the module. The members of the names in `built_in`, which are variables as `a` and fields as `.a`,
    # are not there.
    fn members(self, node: Node, start: string, pending: list[Node]):
        let value = node
        let before = start
        loop value.kind == 'ClassMemberAccess' and value.children.len() > 0:
            let member = value.children.get(0)
            if member.kind != 'ClassMemberAccess' and member.kind != 'CallExpression':
                break
            if not self.built_in.contains(`{before}{value.value}`):
                self.found.add(`.{member.value}`)
                self.found.add(`{value.value}.{member.value}`)
            before := '.'
            for index in 1..value.children.len():
                pending.append(value.children.get(index))
            value := member
        for child in value.children:
            pending.append(child)

    fn walk(self, root: Node) -> set[string]:
        let pending: list[Node] = [root]
        loop pending.len() > 0:
            let node = pending.get(pending.len() - 1)
            let _ = pending.pop()
            self.text(node.value)
            if node.kind == 'ClassMemberAccess':
                self.members(node, '', pending)
            else if (node.kind == 'ReceiverMember' or node.kind == 'SafeMemberExpression') and node.children.len() == 2:
                let selector = node.children.get(1)
                pending.append(node.children.get(0))
                self.found.add(`.{selector.value}`)
                self.members(selector, '.', pending)
            else:
                for child in node.children:
                    pending.append(child)
        return self.found

# The words of code where any of them can name a method, as in a class that replaces it.
fn add_members(words: set[string]):
    let added: list[string] = []
    for word in words:
        let parts = word.split('.')
        added.append(`.{parts.get(parts.len() - 1)}`)
    for word in added:
        words.add(word)

# The statements of a standard module: those that always stay, and the others by the name that they declare.
class StandardModule:
    pub body: list[Node]
    # Places in the body.
    pub declared: map[string, int64] = {}
    pub kept: set[int64] = {}
    pub start: list[Node] = []
    # The functions that no program can name.
    pub private: set[string] = {}
    pub imports: list[Visible] = []
    # The names that it passes on from other modules, and those of them that something needs.
    pub passed_on: set[string] = {}
    pub needed: set[string] = {}
    # The methods that something needs: `statement:member`.
    pub called: set[string] = {}

    fn new(body: list[Node]):
        self.body = body
        let from_names: set[string] = {}
        for index in 0..body.len():
            let statement = body.get(index)
            let node = declaration_of(statement)
            if node.kind == 'FunctionDeclaration' or node.kind == 'ClassDeclaration':
                self.declared.set(node.value, index)
                if node.kind == 'FunctionDeclaration' and not exported(statement):
                    self.private.add(node.value)
            else if node.kind == 'ImportStatement':
                let visible = imported(node)
                for alias in visible.names.keys():
                    from_names.add(alias)
                self.imports.append(visible)
            else if statement.kind == 'ExportDeclaration' and statement.value == 'names':
                for child in statement.children:
                    if from_names.contains(child.value):
                        self.passed_on.add(child.value)
            else:
                self.start.append(statement)

    fn dropped(self, name: string) -> bool:
        let place = self.declared.get(name, -1)
        return place >= 0 and not self.kept.contains(place)

    fn gone(self, name: string) -> bool:
        return self.passed_on.contains(name) and not self.needed.contains(name)

    fn called_members(self, place: int64) -> set[int64]:
        let found: set[int64] = {}
        for index in 0..declaration_of(self.body.get(place)).children.len():
            let member = declaration_of(self.body.get(place)).children.get(index)
            if method_of(member) is Node and self.called.contains(`{place}:{index}`):
                found.add(index)
        return found

# A method of a class that stays, which waits for something to name it.
class Waiting:
    pub source: string
    pub place: int64
    pub member: int64
    pub imports: list[Visible]

    fn new(source: string, place: int64, member: int64, imports: list[Visible]):
        self.source = source
        self.place = place
        self.member = member
        self.imports = imports

class Pruner:
    pattern: Regex
    modules: map[string, StandardModule] = {}
    pending: list[Work] = []
    waiting: map[string, list[Waiting]] = {}
    named: set[string] = {}
    # The fields that hold values of the types of the language.
    built_in: set[string] = {}

    fn new(pattern: Regex):
        self.pattern = pattern

    fn words(self, node: Node, variables: set[string] = {}) -> set[string]:
        let built_in: set[string] = {}
        for name in self.built_in:
            built_in.add(name)
        for name in variables:
            built_in.add(name)
        return Words(self.pattern, built_in).walk(node)

    fn add_fields(self):
        let typed: set[string] = {}
        let others: set[string] = {}
        for part in self.modules.values():
            for statement in part.body:
                let node = declaration_of(statement)
                if node.kind != 'ClassDeclaration' and node.kind != 'RecordDeclaration':
                    continue
                for field in node.children:
                    if field.kind == 'ClassAttribute' or field.kind == 'RecordField':
                        if built_in_annotation(field):
                            typed.add(`.{field.value}`)
                        else:
                            others.add(`.{field.value}`)
        for name in typed:
            if not others.contains(name):
                self.built_in.add(name)

    fn call(self, name: string):
        self.named.add(name)
        let methods = self.waiting.get(name, [])
        let _ = self.waiting.remove(name)
        for waiting in methods:
            let part = self.modules.get(waiting.source)
            if part is StandardModule:
                part.called.add(`{waiting.place}:{waiting.member}`)
                let node = declaration_of(part.body.get(waiting.place)).children.get(waiting.member)
                self.pending.append(Work(waiting.imports, self.words(node, built_in_variables(node))))

    fn keep(self, name: string, words: set[string]):
        let found = self.modules.get(name)
        if found is not StandardModule:
            return
        let part: StandardModule = found
        for word in words:
            let place = part.declared.get(word, -1)
            if place >= 0 and not part.kept.contains(place):
                part.kept.add(place)
                let seen = [Visible(name)]
                for visible in part.imports:
                    seen.append(visible)
                let statement = part.body.get(place)
                let node = declaration_of(statement)
                let variables: set[string] = {}
                if node.kind == 'FunctionDeclaration':
                    variables := built_in_variables(node)
                self.pending.append(Work(seen, self.words(with_methods(statement, {}), variables)))
                if node.kind == 'ClassDeclaration':
                    self.wait_for_methods(name, place, node, seen)
            else if part.passed_on.contains(word) and not part.needed.contains(word):
                part.needed.add(word)
                self.pending.append(Work(part.imports, {word}))

    fn wait_for_methods(self, name: string, place: int64, node: Node, seen: list[Visible]):
        for index in 0..node.children.len():
            let member = node.children.get(index)
            let method = method_of(member)
            if method is not Node:
                continue
            # The compiler calls `x.set_in_place(v)` where the program says `x := x.set(v)`.
            let written = method.value
            let called = written.ends_with('_in_place') ? written.slice(0, written.len() - 9) : written
            if derived_module(called) == JSON_MODULE:
                called := JSON_MODULE
            let queue = self.waiting.get(called, [])
            queue.append(Waiting(name, place, index, seen))
            self.waiting.set(called, queue)
            if self.named.contains(called):
                self.call(called)

    fn root(self, name: string, body: list[Node]):
        let imports: list[Visible] = []
        let aliases: list[string] = []
        for node in body:
            if node.kind == 'ImportStatement':
                let visible = imported(node)
                for alias in visible.names.keys():
                    aliases.append(alias)
                imports.append(visible)
        for node in body:
            let words = self.words(node)
            add_members(words)
            if node.kind == 'ImportStatement':
                for alias in aliases:
                    words.add(alias)
            self.pending.append(Work(imports, words))

    fn standard_start(self, name: string, part: StandardModule):
        for statement in part.start:
            # The declarations of the protocols name their methods, and that is no use of them.
            let words: set[string] = {}
            for word in self.words(statement):
                if derived_module(word) != name:
                    words.add(word)
            add_members(words)
            let seen = [Visible(name)]
            for visible in part.imports:
                seen.append(visible)
            self.pending.append(Work(seen, words))

    fn solve(self):
        loop self.pending.len() > 0:
            let work = self.pending.get(self.pending.len() - 1)
            let _ = self.pending.pop()
            let members: list[string] = []
            let derived: set[string] = {}
            for word in work.words:
                let plain = word
                if word.starts_with('.'):
                    plain := word.slice(1, word.len())
                    members.append(plain)
                let source = derived_module(plain)
                if source != '':
                    derived.add(source)
            for word in members:
                if not self.named.contains(word):
                    self.call(word)
            for source in derived:
                let part = self.modules.get(source)
                if part is StandardModule:
                    # What `@derive` and the methods of a type call.
                    self.keep(source, part.private)
                    if source == JSON_MODULE:
                        self.call(JSON_MODULE)
            for visible in work.imports:
                if self.modules.contains(visible.source):
                    self.keep(visible.source, visible.named(work.words))

    # An import or a list of exports without the names of declarations that are gone.
    fn without_names(self, node: Node, own: StandardModule) -> Option[Node]:
        let kept: list[Node] = []
        if node.kind == 'ExportDeclaration' and node.value == 'names':
            for child in node.children:
                if not own.gone(child.value):
                    kept.append(child)
        else if node.kind == 'ImportStatement' and has_names(node):
            let found = self.modules.get(node.value)
            if found is not StandardModule:
                return node
            let source: StandardModule = found
            for child in node.children:
                if not source.gone(child.value) and not source.dropped(child.value):
                    kept.append(child)
        else:
            return node
        if kept.len() == 0:
            return None
        return Node(node.kind, node.value, node.token, kept)

    fn rebuilt(self, part: StandardModule) -> list[Node]:
        let classes: set[int64] = {}
        let declared: set[int64] = {}
        for place in part.declared.values():
            declared.add(place)
        let body: list[Node] = []
        for place in 0..part.body.len():
            let statement = part.body.get(place)
            if declared.contains(place) and not part.kept.contains(place):
                continue
            let node = statement
            if part.kept.contains(place) and declaration_of(statement).kind == 'ClassDeclaration':
                node := with_methods(statement, part.called_members(place))
            let written = self.without_names(node, part)
            if written is Node:
                body.append(written)
        return body

# A server of std.network.http only links OpenSSL in a program that can name its certificate. In the others the
# routine that would use it is another one, which is an error: never a server without TLS.
fn listening_as_asked(modules: list[SyntaxModule], pattern: Regex):
    let server: Option[SyntaxModule] = None
    let has_name = false
    for part in modules:
        if part.name == SERVER_MODULE:
            server := part
        if not part.name.starts_with('std.'):
            for node in part.body:
                if Words(pattern, {}).walk(node).contains('certificate'):
                    has_name := true
    if server is not SyntaxModule:
        return
    let body: list[Node] = []
    for node in server.body:
        let name = node.kind == 'FunctionDeclaration' ? node.value : ''
        if name == 'listen_without_tls' and not has_name:
            body.append(Node(node.kind, 'listen_with_tls', node.token, node.children))
        else if name != (has_name ? 'listen_without_tls' : 'listen_with_tls'):
            body.append(node)
    server.body := body

# Change the bodies of the standard modules among all modules of a program. `prelude` has the protocols of
# std.language.core by their names.
export fn without_unused_std(modules: list[SyntaxModule], prelude: map[string, Node]):
    let pattern = regex.compile(r'\w+')
    listening_as_asked(modules, pattern)
    let pruner = Pruner(pattern)
    for part in modules:
        if part.name.starts_with('std.') and part.name != WHOLE_MODULE:
            pruner.modules.set(part.name, StandardModule(part.body))
    if pruner.modules.len() == 0:
        return
    pruner.add_fields()
    for name in UNNAMED:
        pruner.named.add(name)
    for node in prelude.values():
        if node.kind == 'ProtocolDeclaration':
            for member in node.children:
                if member.kind == 'ProtocolMethod':
                    pruner.named.add(member.value)
    for part in modules:
        let standard = pruner.modules.get(part.name)
        if standard is StandardModule:
            pruner.standard_start(part.name, standard)
        else:
            pruner.root(part.name, part.body)
    pruner.solve()
    for part in modules:
        let standard = pruner.modules.get(part.name)
        if standard is StandardModule:
            part.body := pruner.rebuilt(standard)
