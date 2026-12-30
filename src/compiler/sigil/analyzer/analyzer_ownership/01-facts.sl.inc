from analyzer_pipes import lower_pipe_stage, replace_pipe_placeholder
from analyzer_patterns import irrefutable
from analyzer_effects import EffectOperations, HandlerCoverage
from lexer_core import Token
from parser_ast import Node
from analyzer_classes import ClassLayout, ClassMethod
from analyzer_purity import purity_site
from analyzer_records import ModuleExports, RecordLayout, RecordLayouts
from analyzer_symbols import AnalysisIssue, Binding, GenericParameters, Signature

export record OwnershipResult:
    issue: Option[AnalysisIssue] = None
    unsupported: Option[Token] = None
    additional: list[AnalysisIssue] = []

class OwnedPlace:
    pub name: string
    pub kind: string
    pub word: string
    pub declared: Token
    pub ended: Option[Token] = None
    pub reason: string = ''
    pub given_to: string = ''
    pub held: bool = false
    pub held_depth: int64 = -1

    fn new(name: string, kind: string, word: string, declared: Token):
        self.name = name
        self.kind = kind
        self.word = word
        self.declared = declared

class OwnershipPath:
    pub places: map[string, OwnedPlace]
    pub token: Token
    pub reason: string

    fn new(places: map[string, OwnedPlace], token: Token, reason: string):
        self.places = places
        self.token = token
        self.reason = reason

class OwnershipLoop:
    pub outer: map[string, OwnedPlace]
    pub breaks: list[OwnershipPath] = []
    pub turns: list[OwnershipPath] = []
    pub reads: map[string, Token] = {}

    fn new(outer: map[string, OwnedPlace]):
        self.outer = outer

class OwnedExit:
    pub path: OwnershipPath
    pub destination: int64
    pub failure: bool
    pub again: bool

    fn new(path: OwnershipPath, destination: int64, failure: bool, again: bool):
        self.path = path
        self.destination = destination
        self.failure = failure
        self.again = again

class OwnedTry:
    pub before: map[string, OwnedPlace]
    pub loop_depth: int64
    pub catches: bool = false
    pub cleans: bool = false
    pub failures: list[OwnershipPath] = []
    pub leaving: list[OwnedExit] = []

    fn new(before: map[string, OwnedPlace], loop_depth: int64):
        self.before = before
        self.loop_depth = loop_depth

class OwnershipWalker:
    tries: list[OwnedTry] = []
    handlers: list[HandlerCoverage] = []
    distributed_calls: set[string]
    catalog: map[string, EffectOperations]
    enclosing: map[string, OwnedPlace] = {}
    outward: list[tuple[Token, string, string, list[string]]] = []
    running: Option[Node] = None
    places: map[string, OwnedPlace] = {}
    finishers: map[string, Signature]
    local_names: set[string] = {}
    loops: list[OwnershipLoop] = []
    bindings: list[Binding]
    scope: string
    records: RecordLayouts
    evaluating: set[string] = {}
    reported: set[string] = {}
    builtin_clone: bool
    active_generics: GenericParameters = GenericParameters()
    member_receivers: map[string, string]
    iterator_sites: set[string]
    result: OwnershipResult = OwnershipResult {}
    additional: list[AnalysisIssue] = []

    fn new(finishers: map[string, Signature], bindings: list[Binding], scope: string, records: RecordLayouts,
           builtin_clone: bool, member_receivers: map[string, string], iterator_sites: set[string], catalog: map[string, EffectOperations],
           distributed_calls: set[string]):
        self.distributed_calls = distributed_calls
        self.catalog = catalog
        self.finishers = finishers
        self.bindings = bindings
        self.scope = scope
        self.records = records
        self.builtin_clone = builtin_clone
        self.member_receivers = member_receivers
        self.iterator_sites = iterator_sites

    fn unknown(self, token: Token) -> None:
        if self.result.unsupported is None:
            self.result := OwnershipResult { issue: self.result.issue, unsupported: token }

    fn problem(self, place: OwnedPlace, token: Token, code: string, message: string, help: string = '', suspended: bool = false) -> None:
        let key = `{place.name}:{place.declared.line}:{place.declared.column}`
        if self.reported.contains(key) or self.result.unsupported is not None:
            return
        # A report retires this declaration across all branch snapshots.
        self.reported.add(key)
        let note = ''.join(['`', place.name, '` is declared on line ', string(place.declared.line)])
        let ended = place.ended
        if suspended:
            note := `{note}. A handler can run the code after this call twice, or never`
        else if ended is Token and place.held:
            note := `{note}. A handler can run the code after the call on line {ended.line} twice, or never`
        else if ended is Token:
            note := `{note} and {place.reason} on line {ended.line}`
        let issue = AnalysisIssue { token: token, code: code, message: ''.join(['`', place.name, '` ', message]), note: note, help: help }
        self.record_issue(issue)

    fn include_nested(self, checked: OwnershipResult) -> None:
        let issue = checked.issue
        if issue is AnalysisIssue:
            self.record_issue(issue)
        for more in checked.additional:
            self.record_issue(more)
        let missing = checked.unsupported
        if missing is Token:
            self.unknown(missing)

    fn record_issue(self, issue: AnalysisIssue) -> None:
        if self.result.issue is None:
            self.result := OwnershipResult { issue: issue }
        else:
            self.additional.append(issue)

    fn use(self, node: Node, position: string) -> None:
        let place = self.places.get(node.value)
        if place is not OwnedPlace:
            let outer = self.enclosing.get(node.value)
            if outer is OwnedPlace and not self.local_names.contains(node.value):
                self.problem(outer, node.token, 'E0395', `is {outer.word} and cannot be used in a function or a handler inside this one`)
            return
        for cycle in self.loops:
            if cycle.outer.get(place.name) is not None and cycle.reads.get(place.name) is None:
                cycle.reads.set(place.name, node.token)
        if place.held:
            self.problem(place, node.token, 'E0395', `cannot be used after {place.reason}`)
        else if place.ended is not None:
            self.problem(place, node.token, 'E0395', `was {place.reason} above`)
        else if position == 'alias':
            self.problem(place, node.token, 'E0395', `is {place.word} and cannot have a second name`,
                         help=self.records.base(place.kind) in ['Option', 'Union'] ? self.member_advice(place) : ''.join(['Use `', place.name, '` itself: this value has one name']))
        else if position in ['return', 'store']:
            place.ended := node.token
            place.reason := position == 'return' ? 'returned' : 'stored in another value'
