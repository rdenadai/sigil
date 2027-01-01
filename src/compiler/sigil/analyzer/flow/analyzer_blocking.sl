from lexer_core import Token
from parser_ast import Node
from analyzer_symbols import GenericParameters, Signature

export class BlockingEdge:
    pub caller: Signature
    pub callee: Signature
    pub token: Token
    pub precise: bool

    fn new(caller: Signature, callee: Signature, token: Token, precise: bool):
        self.caller = caller
        self.callee = callee
        self.token = token
        self.precise = precise

export class FunctionReference:
    pub target: Signature
    pub token: Token
    pub assignment: bool
    pub supplied: int64 = -1

    fn new(target: Signature, token: Token, assignment: bool = false):
        self.target = target
        self.token = token
        self.assignment = assignment

export class CheckedMethodUse:
    pub method: Signature
    pub token: Token
    pub code: string
    pub message: string
    pub note: string
    pub help: string

    fn new(method: Signature, token: Token, code: string, message: string, note: string = '', help: string = ''):
        self.method = method
        self.token = token
        self.code = code
        self.message = message
        self.note = note
        self.help = help

export class ProtocolPlacement:
    pub display: string = ''
    pub concrete: string
    pub requirement: string
    pub generics: GenericParameters
    pub token: Token

    fn new(concrete: string, requirement: string, generics: GenericParameters, token: Token):
        self.concrete = concrete
        self.requirement = requirement
        self.generics = generics
        self.token = token

# The functions that the injection pass writes for asynchronous scopes.
export fn cleanup_variant(name: string) -> bool:
    return name.starts_with('.inject.') and (name.ends_with('.awith') or name.ends_with('.arun') or
                                            name.ends_with('.arelease') or name.ends_with('.acleanup'))

export fn infer_blocking(edges: list[BlockingEdge]) -> None:
    let changed = true
    loop changed:
        changed := false
        for edge in edges:
            if edge.callee.blocking and not edge.caller.blocking and not edge.caller.asynchronous:
                edge.caller.blocking := true
                changed := true

export class BoundUse:
    pub generics: GenericParameters
    pub bindings: map[string, string]
    pub active: GenericParameters
    pub token: Token

    fn new(generics: GenericParameters, bindings: map[string, string], active: GenericParameters, token: Token):
        self.generics = generics
        self.bindings = bindings
        self.active = active
        self.token = token

export class ClassTextUse:
    pub node: Node
    pub method: Signature
    pub kind: string

    fn new(node: Node, method: Signature, kind: string):
        self.node = node
        self.method = method
        self.kind = kind
