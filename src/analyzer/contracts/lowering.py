"""Contracts as ordinary code: each function with a contract becomes a check around a call of its body.

    fn half(x: int32) -> int32:             pure fn half$contract$requires1(x: int32) -> bool:
        requires x % 2 == 0                     return x % 2 == 0
        ensures result * 2 == x             fn half$contract$body(x: int32) -> int32:
        return x // 2                           return x // 2
                                            fn half(x: int32) -> int32:
                                                assert half$contract$requires1(x)
                                                let result = half$contract$body(x)
                                                assert half$contract$ensures1(result, x)
                                                return result

So a check needs no rule of its own for early returns, `try`, effects, generics, modules, or function values, and the
clauses of a base class are methods that its overrides inherit.
"""

from copy import deepcopy
from dataclasses import replace
from typing import Any

from src.analyzer.comptime import UNKNOWN_INTEGER
from src.analyzer.contracts.folding import COMPARISONS, MODULE_CONSTANT, Constant, constant
from src.analyzer.contracts.names import body_name, check_name, clause_name, method_owner, shown
from src.analyzer.symbols import ClassSymbol, RecordSymbol, VariableSymbol, qualified_codegen_name
from src.analyzer.types import FLOAT32, FLOAT64, SemanticType
from src.lexer import TokenAnnotationTypes, TokenKeyword, TokenLiteral
from src.parser.schema import (
    ASTClassMethod,
    ASTDeclaration,
    ASTFunctionDeclaration,
    ASTNode,
    ASTType,
    ASTTypeValue,
)

RESULT = ".contract.result"
RECORD = ".contract.record"


def identifier_node(name: object, token: Any) -> ASTNode:
    return ASTNode(ASTType.IDENTIFIER, name, token=token)


def call_node(name: str, arguments: list[ASTNode], type_parameters: tuple[str, ...], token: Any) -> ASTNode:
    node = ASTNode(ASTType.CALL_EXPRESSION, name, arguments, token)
    if type_parameters:
        node.metadata["type_arguments"] = tuple(identifier_node(name, token) for name in type_parameters)
    return node


def _return_type(function: ASTFunctionDeclaration, token: Any) -> ASTNode:
    if function.return_type_node is not None:
        return function.return_type_node
    if function.return_type == TokenAnnotationTypes.NONE:
        return identifier_node(TokenLiteral.NONE, token)
    return identifier_node(function.return_type_name or function.return_type, token)


def _names_in(value: Any) -> set[str]:
    """Every word of an expression that can be the name of a variable."""
    found: set[str] = set()
    pending = [value]
    while pending:
        item = pending.pop()
        if isinstance(item, ASTNode):
            if isinstance(item.value, str):
                found.add(str(item.value))
            pending.extend((item.value, *item.children, *item.metadata.values()))
        elif isinstance(item, (list, tuple)):
            pending.extend(item)
    return found


# Values of these types compare without a call of a function that can stop the program.
_SIMPLE = {
    TokenAnnotationTypes.INT32,
    TokenAnnotationTypes.INT64,
    TokenAnnotationTypes.FLOAT32,
    TokenAnnotationTypes.FLOAT64,
    TokenAnnotationTypes.BOOL,
    TokenAnnotationTypes.BYTE,
    TokenAnnotationTypes.CHAR,
    TokenAnnotationTypes.STRING,
}
_LITERALS = {
    ASTType.INTEGER_LITERAL,
    ASTType.FLOAT_LITERAL,
    ASTType.BOOLEAN_LITERAL,
    ASTType.STRING_LITERAL,
    ASTType.CHAR_LITERAL,
}
_COMPARED = {*COMPARISONS, TokenKeyword.AND, TokenKeyword.OR}


def only_compares(node: ASTNode, simple: set[str]) -> bool:
    """Whether an expression only compares values that are ready, so that no operation in it can fail."""
    if node.type in _LITERALS:
        return True
    if node.type == ASTType.IDENTIFIER:
        return node.value in simple
    if node.type == ASTType.CHAINED_COMPARISON_EXPRESSION:
        known = True
    elif node.type == ASTType.UNARY_EXPRESSION:
        known = node.value == TokenKeyword.NOT
    else:
        known = node.type == ASTType.LOGICAL_EXPRESSION and node.value in _COMPARED
    return known and all(only_compares(child, simple) for child in node.children)


class ContractLoweringMixin:
    def _lower_contracts(self: Any) -> None:
        """Rewrite every function, method and record with a contract, and the overrides of a method with one."""
        declared = [node for node in self._ast.get("contracts", ()) if "contract" in node.metadata]
        classes = [
            symbol
            for node in map(self._decorated_declaration, self._ast.get("body", []))
            if node.type == ASTType.CLASS_DECLARATION
            and isinstance(symbol := self.current_scope.lookup(node.value), ClassSymbol)
        ]
        if not declared and not any(
            "contracts" in base.declaration.metadata
            for symbol in classes
            for base in symbol.base_symbols.values()
            if base.declaration is not None
        ):
            return
        # The methods first: only what they leave is a function or a record.
        for symbol in sorted(classes, key=lambda symbol: len(symbol.mro)):
            self._lower_class(symbol)
        top_level = {id(self._decorated_declaration(node)) for node in self._ast["body"]}
        self._bind_measures(declared)
        made: list[ASTNode] = []
        for node in declared:
            if "contract" not in node.metadata:
                continue
            if node.type == ASTType.MAIN_DECLARATION:
                self._contract_error("`main` has no caller, so it takes no contract", node.metadata["contract"][0])
            if node.type == ASTType.RECORD_DECLARATION:
                made.extend(self._lower_record(node))
                continue
            entries = len(self._contract_entries)
            helpers = self._lower_function(node)
            if id(node) in top_level:
                made.extend(helpers)
            else:
                del self._contract_entries[entries:]  # A local can hide a constant of the module.
                # Inside of the function, so that its body can call the function again.
                for helper in helpers:
                    helper.value.type_parameters = helper.value.type_parameter_bounds = ()
                for item in node.children:
                    for call in (item, *item.children):
                        call.metadata.pop("type_arguments", None)
                node.children[:0] = helpers
        self._ast["body"].extend(made)

    def _contract_error(self: Any, message: str, clause: ASTNode, help: str | None = None) -> None:
        self._raise_error(message, clause, code="E0400", help=help)

    def _clause_function(
        self: Any, clause: ASTNode, name: str, parameters: list[ASTTypeValue], node: ASTNode, body: list[ASTNode]
    ) -> ASTNode:
        """The pure function that tells whether a clause holds."""
        condition = ASTNode(
            ASTType.RETURN_STATEMENT, "return", [clause.children[0]], clause.token, {"contract_clause": clause.value}
        )
        source = node.value
        generic = isinstance(source, ASTFunctionDeclaration)
        function = ASTFunctionDeclaration(
            name,
            list(parameters),  # `_method` adds `self` to it, and the clauses of a function share theirs.
            TokenAnnotationTypes.BOOL,
            type_parameters=source.type_parameters if generic else node.metadata["type_parameters"],
            type_parameter_bounds=source.type_parameter_bounds if generic else node.metadata["type_parameter_bounds"],
            is_pure=True,
        )
        return ASTNode(ASTType.FUNCTION_DECLARATION, function, [*body, condition], clause.token)

    def _clauses(
        self: Any, node: ASTNode, owner: str, function: ASTFunctionDeclaration
    ) -> tuple[list[ASTNode], list[ASTNode]]:
        """Return the clauses of a function, each with the name of its check, and those checks."""
        entries, helpers = [], []
        parameters = [replace(parameter, default=None) for parameter in function.params if parameter.name != "self"]
        source = ASTNode(ASTType.FUNCTION_DECLARATION, function)
        for number, clause in enumerate(node.metadata.pop("contract", ()), start=1):
            taken = parameters
            if clause.value == "ensures":
                if function.is_async or self._own_yields(node):
                    self._contract_error(
                        f"'{function.name}' makes its result later, so it takes no `ensures`",
                        clause,
                        "Check the value where it is made, or state it in the function that uses it",
                    )
                if any(parameter.name == "result" for parameter in parameters):
                    self._contract_error(
                        f"`result` is the value that '{function.name}' returns, so no parameter can have that name",
                        clause,
                        "Give the parameter another name",
                    )
                if not self._returns_none(function):
                    taken = [self._result_parameter(function), *parameters]
            if constant(clause.children[0], {}) is True:
                continue
            name = clause_name(owner, clause.value, number)
            helpers.append(self._clause_function(clause, name, taken, source, []))
            entry = self._entry(clause, name, {parameter.name: parameter.value for parameter in taken})
            entry.metadata["takes_result"] = taken is not parameters
            entries.append(entry)
        return entries, helpers

    def _entry(self: Any, clause: ASTNode, check: str, types: dict[str, TokenAnnotationTypes | None]) -> ASTNode:
        """What the callers, the overrides and the reports of a clause need to know."""
        condition = clause.children[0]
        simple = {name for name, kind in types.items() if kind in _SIMPLE}
        entry = ASTNode(
            ASTType.CONTRACT_CLAUSE,
            clause.value,
            token=clause.token,
            metadata={
                **clause.metadata,
                "check": check,
                # The analysis changes the tree of the clause, so this is another one.
                "condition": deepcopy(condition),
                "names": tuple(types),
                "can_stop": not only_compares(condition, simple),
            },
        )
        self._contract_entries.append(entry)
        return entry

    def _read_module_constants(self: Any) -> None:
        """Let the constant folder see the values of the module constants that the conditions name."""
        declared = {}
        if self._contract_entries:
            for node in map(self._decorated_declaration, self._ast.get("body", [])):
                if node.type == ASTType.CONSTANT_DECLARATION:
                    declared[node.value.name] = node
        for entry in self._contract_entries:
            pending = [entry.metadata["condition"]]
            while pending:
                node = pending.pop()
                pending.extend(node.children)
                if node.type not in {ASTType.IDENTIFIER, ASTType.CLASS_MEMBER_ACCESS}:
                    continue
                if node.value in entry.metadata["names"]:
                    continue
                name = ".".join(str(part.value) for part in (node, *node.children))
                value = self._module_constant(name, declared.get(name))
                if value is not None:
                    node.metadata[MODULE_CONSTANT] = value
        self._contract_entries.clear()

    def _module_constant(self: Any, name: str, node: ASTNode | None) -> Constant | None:
        value: Constant | None
        if node is None:
            symbol = self.current_scope.lookup(name)
            if not isinstance(symbol, VariableSymbol) or not symbol.is_const:
                return None
            value, kind = symbol.compile_time_integer, symbol.type
            value = symbol.compile_time_value if value is None else value
            is_float = kind in {FLOAT32, FLOAT64}
        else:
            kind = node.value.var_type
            if kind not in {*_SIMPLE, TokenAnnotationTypes.INT8, TokenAnnotationTypes.NONE}:
                return None
            value = self._top_level_compile_time_values.get(name)
            value = constant(node.children[0], {}) if value is None else value
            is_float = kind in {TokenAnnotationTypes.FLOAT32, TokenAnnotationTypes.FLOAT64}
        if value is UNKNOWN_INTEGER:
            return None
        return float(value) if is_float and type(value) is int else value

    @staticmethod
    def _returns_none(function: ASTFunctionDeclaration) -> bool:
        return function.return_type_node is None and function.return_type == TokenAnnotationTypes.NONE

    @staticmethod
    def _result_parameter(function: ASTFunctionDeclaration) -> ASTTypeValue:
        return ASTTypeValue(
            "result",
            function.return_type,
            function.return_type_name,
            function.return_type_node,
            has_annotation=True,
        )

    @staticmethod
    def _body_function(function: ASTFunctionDeclaration, name: str) -> ASTFunctionDeclaration:
        """The caller gave every argument already, so the body needs no default."""
        return replace(function, name=name, params=[replace(parameter, default=None) for parameter in function.params])

    def _lower_function(self: Any, node: ASTNode) -> list[ASTNode]:
        """Give a function its checks, and return the functions that they call."""
        function = node.value
        body = body_name(function.name)
        measure = self._take_measure(node)
        entries, helpers = self._clauses(node, function.name, function)

        def call(name: str, arguments: list[ASTNode]) -> ASTNode:
            return call_node(name, arguments, function.type_parameters, node.token)

        if measure is not None:
            helpers += self._lower_measured_function(node, measure, entries, call)
            node.metadata["requires"] = tuple(entry for entry in entries if entry.value == "requires")
            return helpers
        if not entries:
            return []
        moved = {"finishes": node.metadata["finishes"]} if "finishes" in node.metadata else {}
        helpers.append(
            ASTNode(ASTType.FUNCTION_DECLARATION, self._body_function(function, body), node.children, node.token, moved)
        )
        run = call(body, self._own_names(function, node.token))
        node.children = self._checked_body(node, function, entries, run, call)
        node.metadata["requires"] = tuple(entry for entry in entries if entry.value == "requires")
        return helpers

    @staticmethod
    def _own_names(function: ASTFunctionDeclaration, token: Any) -> list[ASTNode]:
        """The parameters of a function as the arguments of a call that it makes."""
        return [identifier_node(parameter.name, token) for parameter in function.params if parameter.name != "self"]

    def _checked_body(
        self: Any, node: ASTNode, function: ASTFunctionDeclaration, entries: list[ASTNode], run: ASTNode, call: Any
    ) -> list[ASTNode]:
        """The statements that check the clauses around `run`, a call of the body."""
        token = node.token

        def check(entry: ASTNode) -> ASTNode:
            arguments = self._own_names(function, entry.token)
            if entry.metadata["takes_result"]:
                arguments.insert(0, identifier_node(RESULT, entry.token))
            target = call(entry.metadata["check"], arguments)
            return ASTNode(ASTType.ASSERT_STATEMENT, "assert", [target], entry.token, {"contract": entry})

        before = [check(entry) for entry in entries if entry.value == "requires"]
        if before:
            before[0].metadata["takes_call"] = True
        after = [check(entry) for entry in entries if entry.value == "ensures"]
        if function.is_async:
            # The call itself checks; the Task runs the body later.
            function.return_type_node = ASTNode(ASTType.GENERIC_TYPE, "Task", [_return_type(function, token)], token)
            function.return_type, function.return_type_name = TokenAnnotationTypes.OBJECT, "Task"
            function.is_async = False
        if self._returns_none(function):
            return [*before, run, *after]
        if not after:
            return [*before, ASTNode(ASTType.RETURN_STATEMENT, "return", [run], token)]
        declared = ASTDeclaration(RESULT, function.return_type, function.return_type_name, function.return_type_node)
        return [
            *before,
            ASTNode(ASTType.VARIABLE_DECLARATION, declared, [run], token),
            *after,
            ASTNode(ASTType.RETURN_STATEMENT, "return", [identifier_node(RESULT, token)], token),
        ]

    def _lower_class(self: Any, symbol: ClassSymbol) -> None:
        """Lower the methods of a class; its bases are ready."""
        node = symbol.declaration
        contracts = {}
        own = {member.value.fn.name for member in node.children if member.type == ASTType.CLASS_METHOD}
        for member in [member for member in node.children if member.type == ASTType.CLASS_METHOD]:
            function = member.value.fn
            virtual = function.name != "new" and not member.value.is_static
            inherited = self._inherited_contract(symbol, function.name, member) if virtual else []
            if "contract" not in member.metadata and not inherited:
                continue
            self._reject_measure(member, "A method")
            for clause in member.metadata.get("contract", ()):
                if function.name == "new" and clause.value == "ensures":
                    self._contract_error(
                        "A constructor takes only `requires`: a class has no invariant",
                        clause,
                        "Use a record with an `invariant`, or a function that builds the object and has the `ensures`",
                    )
                if clause.value == "requires" and virtual and self._bases_with(symbol, function.name):
                    self._contract_error(
                        f"An override cannot add a `requires`: code that calls '{function.name}' through a base "
                        "does not know it",
                        clause,
                        "Write it in the method of the base, or return a Result",
                    )
            entries, helpers = self._clauses(member, self._clause_owner(symbol, function.name), function)
            if function.name == "new":
                for helper in helpers:
                    helper.metadata["before_object"] = True
            node.children.extend(self._method(helper, is_static=not virtual) for helper in helpers)
            entries = [*inherited, *entries]
            member.metadata["requires"] = tuple(entry for entry in entries if entry.value == "requires")
            if virtual and entries:
                contracts[function.name] = tuple(entries)
            if not member.value.is_abstract and entries:
                self._lower_method(node, symbol, member, entries)
        bases = [base.declaration for base in symbol.base_symbols.values() if base.declaration is not None]
        inherited_names = {
            member.value.fn.name for base in bases for member in base.children if member.type == ASTType.CLASS_METHOD
        }
        for name in sorted(inherited_names - own - {"new"}):
            self._check_taken_method(symbol, name, node)
        if contracts:
            node.metadata["contracts"] = contracts

    def _clause_owner(self: Any, symbol: ClassSymbol, name: str) -> str:
        # A class and its base can have the same name in two modules.
        return method_owner(qualified_codegen_name(self._module_namespace, symbol.name), name)

    @staticmethod
    def _method(function: ASTNode, *, is_static: bool) -> ASTNode:
        if not is_static:
            function.value.params.insert(0, ASTTypeValue("self", TokenAnnotationTypes.NONE))
        return ASTNode(
            ASTType.CLASS_METHOD,
            ASTClassMethod(function.value, is_static, is_pub=True),
            function.children,
            function.token,
            function.metadata,
        )

    def _lower_method(self: Any, node: ASTNode, symbol: ClassSymbol, member: ASTNode, entries: list[ASTNode]) -> None:
        function = member.value.fn
        constructor = function.name == "new"

        def call(name: str, arguments: list[ASTNode]) -> ASTNode:
            called = call_node(name, arguments, function.type_parameters, member.token)
            if not (member.value.is_static or constructor):
                return ASTNode(ASTType.CLASS_MEMBER_ACCESS, "self", [called], member.token)
            access = ASTNode(ASTType.CLASS_MEMBER_ACCESS, symbol.name, [called], member.token)
            if symbol.type_parameters:
                access.metadata["type_arguments"] = tuple(
                    identifier_node(name, member.token) for name in symbol.type_parameters
                )
            return access

        body = body_name(self._clause_owner(symbol, function.name))
        run = call(body, self._own_names(function, member.token))
        if constructor:
            # Only a constructor can set the fields, so its body stays; `requires` runs before `super(...)`.
            member.children[:0] = self._checked_body(member, function, entries, run, call)[:-1]
            return
        moved = {"finishes": member.metadata["finishes"]} if "finishes" in member.metadata else {}
        helper = ASTNode(
            ASTType.CLASS_METHOD,
            replace(member.value, fn=self._body_function(function, body), is_override=False, is_pub=True),
            member.children,
            member.token,
            moved,
        )
        member.children = self._checked_body(member, function, entries, run, call)
        node.children.append(helper)

    @staticmethod
    def _bases_with(symbol: ClassSymbol, name: str) -> list[ClassSymbol]:
        """The bases that declare a method, in the resolution order."""
        return [
            base
            for base in symbol.base_symbols.values()
            if base.declaration is not None
            and any(
                member.type == ASTType.CLASS_METHOD and member.value.fn.name == name and not member.value.is_static
                for member in base.declaration.children
            )
        ]

    @staticmethod
    def _contract_of(symbol: ClassSymbol, name: str) -> dict[str, ASTNode]:
        entries = symbol.declaration.metadata.get("contracts", {}).get(name, ())
        return {entry.metadata["check"]: entry for entry in entries}

    def _inherited_contract(self: Any, symbol: ClassSymbol, name: str, node: ASTNode) -> list[ASTNode]:
        """The clauses that an override keeps: those of every base that has the method."""
        kept: dict[str, ASTNode] = {}
        required = None
        for base in self._bases_with(symbol, name):
            contract = self._contract_of(base, name)
            requires = {check for check, entry in contract.items() if entry.value == "requires"}
            if required is not None and requires != required[1]:
                self._different_requires(symbol, name, required[0], base, node)
            required = required or (base, requires)
            kept.update(contract)
        return list(kept.values())

    def _check_taken_method(self: Any, symbol: ClassSymbol, name: str, node: ASTNode) -> None:
        """A class that takes a method from one of several bases also makes the promises of the others."""
        bases = self._bases_with(symbol, name)
        if len(bases) < 2:
            return
        contract = self._contract_of(bases[0], name)
        requires = {check for check, entry in contract.items() if entry.value == "requires"}
        for base in bases[1:]:
            other = self._contract_of(base, name)
            if {check for check, entry in other.items() if entry.value == "requires"} != requires:
                self._different_requires(symbol, name, bases[0], base, node)
            if not set(other) <= set(contract):
                self._contract_error(
                    f"'{symbol.name}' takes '{name}' from '{bases[0].name}', which does not keep the contract of "
                    f"'{base.name}.{name}'",
                    node,
                    f"Override '{name}' in '{symbol.name}'",
                )

    def _different_requires(
        self, symbol: ClassSymbol, name: str, first: ClassSymbol, second: ClassSymbol, node: Any
    ) -> None:
        self._contract_error(
            f"The bases '{first.name}' and '{second.name}' of '{symbol.name}' require different things for '{name}'",
            node,
            "Code that calls the method through one base does not know what the other requires",
        )

    def _lower_record(self: Any, node: ASTNode) -> list[ASTNode]:
        """Make the functions that check a new value of a record. Each literal of the record becomes a call of it."""
        name = str(node.value)
        invariants = node.metadata.pop("contract")
        if node.metadata.get("repr_c"):
            self._contract_error("C code can build a value of a @repr(C) record, so it has no invariant", invariants[0])
        token = node.token
        type_parameters = node.metadata["type_parameters"]
        kind = identifier_node(name, token)
        if type_parameters:
            kind = ASTNode(
                ASTType.GENERIC_TYPE, name, [identifier_node(item, token) for item in type_parameters], token
            )
        parameter = ASTTypeValue(
            RECORD, TokenAnnotationTypes.OBJECT, name, kind if type_parameters else None, has_annotation=True
        )
        entries: list[ASTNode] = []
        helpers = []
        checks = []
        for number, clause in enumerate(invariants, start=1):
            if constant(clause.children[0], {}) is True:
                continue
            used = _names_in(clause.children[0])
            fields = [
                ASTNode(
                    ASTType.VARIABLE_DECLARATION,
                    ASTDeclaration(field.value.name, TokenAnnotationTypes.NONE),
                    [
                        ASTNode(
                            ASTType.CLASS_MEMBER_ACCESS,
                            RECORD,
                            [ASTNode(ASTType.CLASS_MEMBER_ACCESS, field.value.name, token=clause.token)],
                            clause.token,
                        )
                    ],
                    clause.token,
                )
                for field in node.children
                if field.value.name in used
            ]
            check = clause_name(name, clause.value, number)
            helpers.append(self._clause_function(clause, check, [parameter], node, fields))
            entries.append(
                self._entry(clause, check, {field.value.name: field.value.attr_type for field in node.children})
            )
            call = call_node(check, [identifier_node(RECORD, clause.token)], type_parameters, clause.token)
            checks.append(ASTNode(ASTType.ASSERT_STATEMENT, "assert", [call], clause.token, {"contract": entries[-1]}))
        if not checks:
            return []
        checks[0].metadata["takes_call"] = True
        function = ASTFunctionDeclaration(
            check_name(name),
            [parameter],
            TokenAnnotationTypes.OBJECT,
            name,
            kind if type_parameters else None,
            type_parameters,
            node.metadata["type_parameter_bounds"],
        )
        checks.append(ASTNode(ASTType.RETURN_STATEMENT, "return", [identifier_node(RECORD, token)], token))
        node.metadata["contract_check"] = function.name
        helpers.append(ASTNode(ASTType.FUNCTION_DECLARATION, function, checks, token, {"requires": tuple(entries)}))
        return helpers

    def _bind_record_checks(self: Any) -> None:
        """Keep the check of each record with its declaration, where a module that imports the record finds it."""
        for node in self._ast.get("contracts", ()):
            if check := node.metadata.get("contract_check"):
                node.metadata["contract_check_symbol"] = self.current_scope.lookup(check)

    def _check_new_record(self: Any, record: RecordSymbol, node: ASTNode, kind: SemanticType) -> None:
        """Turn the literal of a record with an invariant into a call of its check, on the same literal."""
        declaration = record.declaration
        check = declaration.metadata.get("contract_check_symbol") if isinstance(declaration, ASTNode) else None
        if check is None or "contract_checked" in node.metadata:
            return
        literal = ASTNode(node.type, node.value, node.children, node.token, {**node.metadata, "contract_checked": True})
        self._record_type(literal, kind)
        node.type, node.value, node.children = ASTType.CALL_EXPRESSION, check.name, [literal]
        node.metadata = {"resolved_symbol": check}
        self._visit_CallExpression(node)

    def _check_contract_call(self: Any, node: ASTNode, symbol: Any) -> None:
        """Mark a call of a function with a `requires`, and report one that its literal arguments break."""
        self._check_lemma_call(node, symbol)
        declaration = getattr(symbol, "declaration", None)
        clauses = declaration.metadata.get("requires") if isinstance(declaration, ASTNode) else None
        if not clauses:
            return
        node.metadata["contract_call"] = True
        for clause in clauses:
            values = {**self._given_values(node, clause), **self._known_lengths()}
            if constant(clause.metadata["condition"], values) is not False:
                continue
            if clause.value == "where":
                self._reject_refined_value(node, clause, values.get("value"), shown(symbol.name))
            else:
                self._raise_error(
                    f"This {'value' if clause.value == 'invariant' else 'call'} breaks the contract of "
                    f"'{shown(symbol.name)}': {clause.metadata['source_text']}",
                    node,
                    code="E0401",
                    note=clause.metadata.get("message"),
                )

    @staticmethod
    def _given_values(node: ASTNode, clause: ASTNode) -> dict[str, Constant]:
        """The constants that a call gives to the names of a clause."""
        if clause.value == "invariant":
            fields = node.children[0].children
            if any(field.type == ASTType.SPREAD_EXPRESSION for field in fields):
                return {}
            pairs = [(str(field.value), field.children[0]) for field in fields]
        else:
            pairs = [
                (name, argument)
                for name, argument in zip(
                    clause.metadata["names"], node.metadata.get("bound_arguments", ()), strict=False
                )
                if argument is not None
            ]
        found = ((name, constant(value, {})) for name, value in pairs)
        return {name: value for name, value in found if value is not None}
