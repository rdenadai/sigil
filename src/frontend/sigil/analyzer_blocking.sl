from lexer_core import Token
from analyzer_symbols import Signature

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

    fn new(target: Signature, token: Token):
        self.target = target
        self.token = token

export fn infer_blocking(edges: list[BlockingEdge]) -> None:
    let changed = true
    loop changed:
        changed := false
        for edge in edges:
            if edge.callee.blocking and not edge.caller.blocking and not edge.caller.asynchronous:
                edge.caller.blocking := true
                changed := true
