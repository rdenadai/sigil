from lexer_core import Token
from parser_ast import Node

export record AnalysisIssue:
    token: Token
    code: string
    message: string
    note: string = ''
    help: string = ''
    rejected_union: string = ''

export record ScalarConstant:
    number: int64
    real: float64
    text: string

export record Binding:
    name: string
    type_name: string
    scope: string
    token: Token
    mutable: bool
    integer_value: Option[int64] = None
    scalar_constant: Option[ScalarConstant] = None
    parameter: bool = false
    pattern_name: bool = false
    module_name: string = ''
    local_name: string = ''
    # The arguments a callable needs, when it names a function that has defaults. -1 means the type knows them.
    callable_required: int64 = -1
    # The applied type of a callable, which the written type is not.
    callable_kind: string = ''

# A call that leaves out a default of a callable, kept until the module knows the writes.
export record CallableDefaultCheck:
    token: Token
    binding: int64
    address: string
    name: string

export record Annotation:
    kind: string
    token: Token
    value: string
    inferred: string
    reference_module: string = ''
    reference_name: string = ''
    binding_index: int64 = -1
    variant: string = ''
    selects_member: bool = false

# The callable remembers its receiver, and a generic method can be
# specialized either explicitly or by the expected callback signature.
export class MethodCallback:
    pub token: Token
    pub member: Node
    pub receiver: string
    pub owner: string
    pub is_static: bool
    pub arguments: list[string]

    fn new(token: Token, member: Node, receiver: string, owner: string, is_static: bool, arguments: list[string]):
        self.token = token
        self.member = member
        self.receiver = receiver
        self.owner = owner
        self.is_static = is_static
        self.arguments = arguments

export record OpenVariant:
    advice: string
    label: string
    token: Token

export record CallPlacement:
    kind: string
    token: Token
    value: string
    positions: list[int64]
    names: list[string] = []
    types: list[string] = []
    owners: list[string] = []

export record SpecializedCall:
    kind: string
    token: Token
    value: string
    positions: list[int64]
    arguments: list[string]
    types: list[string]
    bindings: list[string]

export record LargeFloat:
    token: Token
    spelling: string
    kind: string
    explicit: bool

export class GenericParameters:
    pub names: list[string] = []
    pub bounds: map[string, list[string]] = {}
    pub aliases: map[string, string] = {}

export record PureMethodUse:
    receiver: string
    bound: string
    name: string
    subject: string
    promised: bool
    is_static: bool = false
    variant_pattern: string = ''
    variant_part: string = ''
    clause: string = ''
    site: Option[Token] = None

export class Signature:
    pub name: string
    pub token: Token
    pub parameters: list[Node]
    pub parameter_types: list[string]
    pub generics: GenericParameters
    pub return_type: string
    pub body: list[Node]
    pub module_name: string = ''
    pub class_callable: bool = false
    pub class_constructor: bool = false
    pub class_bindings: map[string, string] = {}
    pub class_instantiation: string = ''
    pub type_uses: list[string] = []
    pub arm_collections: list[tuple[string, list[tuple[string, string]]]] = []
    pub tuple_copies: list[string] = []
    pub stored_fields: list[string] = []
    pub pure_methods: list[PureMethodUse] = []
    pub pure_variants: map[string, tuple[string, string]] = {}
    pub capture_floor: int64 = -1
    pub hash_uses: list[string] = []
    pub boxed_records: list[tuple[string, string]] = []
    pub print_uses: list[string] = []
    pub text_casts: list[string] = []
    pub text_members: list[string] = []
    pub asynchronous: bool = false
    pub blocking: bool = false
    pub generator_element: string = ''
    pub pure: bool = false
    pub proof_only: bool = false
    pub effects: list[string] = []
    pub default_effects: map[string, set[string]] = {}
    pub inherited_defaults: list[set[string]] = []
    pub finish_parameter: string = ''
    pub c_import_name: string = ''
    pub c_export_name: string = ''
    pub c_variadic: bool = false
    pub native_intrinsic: string = ''
    pub test_generators: map[int64, Signature] = {}
    pub recursive_measure: Option[Node] = None
    pub measure_group: string = ''
    pub matrix_sources: list[tuple[string, string, string]] = []
    pub order_uses: list[tuple[string, string]] = []
    pub comparison_uses: list[string] = []
    pub iteration_uses: list[string] = []

    fn new(name: string, token: Token, parameters: list[Node], parameter_types: list[string], return_type: string, body: list[Node], generics: GenericParameters):
        self.name = name
        self.token = token
        self.parameters = parameters
        self.parameter_types = parameter_types
        self.generics = generics
        self.return_type = return_type
        self.body = body

    pub fn parameter_index(self, name: string) -> int64:
        for index in 0..self.parameters.len():
            if self.parameters.get(index).value == name:
                return index
        return -1

export class CopyCall:
    pub caller: Option[Signature]
    pub target: Signature
    pub bindings: map[string, string]
    pub token: Token
    pub collections: int64 = 0
    pub methods: int64 = 0
    pub overrides_only: bool = false
    pub tuples: int64 = 0
    pub fields: int64 = 0

    fn new(caller: Option[Signature], target: Signature, bindings: map[string, string], token: Token):
        self.caller = caller
        self.target = target
        self.bindings = bindings
        self.token = token

export class CollectionCheck:
    pub signature: Signature
    pub bindings: map[string, string]
    pub checked: int64
    pub checked_hashes: int64
    pub checked_matrix_sources: int64 = 0
    pub checked_orders: int64 = 0
    pub checked_comparisons: int64 = 0
    pub token: Token

    fn new(signature: Signature, bindings: map[string, string], checked: int64, checked_hashes: int64, token: Token):
        self.signature = signature
        self.bindings = bindings
        self.checked = checked
        self.checked_hashes = checked_hashes
        self.checked_matrix_sources := signature.matrix_sources.len()
        self.checked_orders := signature.order_uses.len()
        self.checked_comparisons := signature.comparison_uses.len()
        self.token = token

export class LexicalScope:
    pub names: map[string, int64]

    fn new(names: map[string, int64]):
        self.names = names

export record ProtocolWitness:
    concrete: string
    requirement: string
