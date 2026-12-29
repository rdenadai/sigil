from parser_ast import Node
from lexer_core import Token
from analyzer_symbols import GenericParameters, Signature

export class ClassField:
    pub node: Node
    pub kind: string
    pub initialized: bool
    pub constant: bool
    pub public: bool
    pub eager: bool = false
    pub initializer_effects: set[string] = {}
    pub qualified_name: string = ''

    fn new(node: Node, kind: string, initialized: bool, constant: bool, public: bool):
        self.node = node
        self.kind = kind
        self.initialized = initialized
        self.constant = constant
        self.public = public

export class ClassMethod:
    pub node: Node
    pub signature: Signature
    pub is_static: bool
    pub public: bool
    pub explicit_self: bool
    pub synthetic: bool = false
    pub is_abstract: bool = false
    pub derived: string = ''
    pub available: bool = true

    fn new(node: Node, signature: Signature, is_static: bool, public: bool, explicit_self: bool):
        self.node = node
        self.signature = signature
        self.is_static = is_static
        self.public = public
        self.explicit_self = explicit_self

export class ClassLayout:
    pub node: Node
    pub name: string
    pub module_name: string = ''
    pub generics: GenericParameters = GenericParameters()
    pub self_kind: string = ''
    pub is_abstract: bool = false
    pub base_types: list[string] = []
    pub bases: list[string] = []
    pub order: list[string] = []
    pub fields: map[string, ClassField] = {}
    pub static_fields: map[string, ClassField] = {}
    pub methods: map[string, ClassMethod] = {}
    pub precondition_owners: map[string, string] = {}
    pub derived_fields: list[string] = []
    pub ready: bool = false
    pub resolving: bool = false
    pub constructors_ready: bool = false
    pub constructor_dispatches: bool = false

    fn new(node: Node, name: string):
        self.node = node
        self.name = name

export fn first_method_precondition(signature: Signature) -> Option[Node]:
    for part in signature.body:
        if part.kind != 'ContractClause':
            break
        if part.value == 'requires':
            return part
    return None

export fn has_method_postcondition(signature: Signature) -> bool:
    for part in signature.body:
        if part.kind != 'ContractClause':
            break
        if part.value == 'ensures':
            return true
    return false

export class StaticTarget:
    pub layout: ClassLayout
    pub member: Node

    fn new(layout: ClassLayout, member: Node):
        self.layout = layout
        self.member = member

export record ClassDispatch:
    name: string
    start: int64

export record StaticRoot:
    name: string
    token: Token

# Track dependencies by declaration. Module statements are the only roots
# that can execute before module initialization completes.
export class StaticInitialization:
    pub fields: map[string, ClassField] = {}
    pub roots: list[StaticRoot] = []
    pub dependencies: map[string, list[string]] = {}
    pub context: string = ''

    pub fn depend(self, target: string) -> None:
        if self.context == '' or self.fields.len() == 0:
            return
        let targets = self.dependencies.get(self.context, [])
        if not targets.contains(target):
            targets.append(target)
            self.dependencies.set(self.context, targets)

export fn mentions_array_type(node: Node) -> bool:
    if node.kind == 'TypeAnnotation' and node.value == 'ARRAY':
        return true
    for child in node.children:
        if mentions_array_type(child):
            return true
    return false

export fn eager_static_value(node: Node) -> bool:
    if node.kind not in ['IntegerLiteral', 'FloatLiteral', 'BooleanLiteral', 'ByteLiteral', 'CharLiteral',
                         'ComplexLiteral', 'StringLiteral', 'NoneLiteral', 'ListLiteral', 'TupleLiteral', 'MapLiteral', 'MapEntry', 'SetLiteral', 'UnaryExpression']:
        return false
    for child in node.children:
        if not eager_static_value(child):
            return false
    return true

export fn class_modifier(node: Node, flag: string) -> bool:
    let index = node.kind in ['ClassMethod', 'ProtocolMethod'] ? 0 : node.children.len() - 1
    for modifier in node.children.get(index).children:
        if modifier.value == flag:
            return true
    return false

export fn merge_class_orders(sequences: list[list[string]]) -> Option[list[string]]:
    let heads: list[int64] = []
    for _ in sequences:
        heads.append(0)
    let order: list[string] = []
    loop:
        let remaining = false
        let candidate = ''
        for i in 0..sequences.len():
            let sequence = sequences.get(i)
            let head = heads.get(i)
            if head == sequence.len():
                continue
            remaining := true
            let name = sequence.get(head)
            let reachable = true
            for j in 0..sequences.len():
                let other = sequences.get(j)
                let tail = heads.get(j) + 1
                if tail >= other.len():
                    continue
                for position in tail..other.len():
                    if other.get(position) == name:
                        reachable := false
            if reachable:
                candidate := name
                break
        if not remaining:
            return order
        if candidate == '':
            return None
        order.append(candidate)
        for i in 0..sequences.len():
            let head = heads.get(i)
            let sequence = sequences.get(i)
            if head < sequence.len() and sequence.get(head) == candidate:
                heads.set(i, head + 1)
