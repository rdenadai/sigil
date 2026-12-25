"""Give every local its own name in the functions whose lowering reads a local away from its declaration.

The CPS lowering splits a function over many LLVM functions and copies code over the exits of a block, where a local is
found by its name. A name that two declarations share would then reach the wrong variable: one that a block hides, or
one of a block that already ended. Resolving each reference to its declaration once, here, keeps the scope rules out of
every emitter.

The default of a function declared in a body has the same need: a call that omits it evaluates it in the scope of the
call, where another local can hide a name that it reads.
"""

from dataclasses import replace
from itertools import count

from src.analyzer.symbols import EffectSymbol, ModuleSymbol, VariableSymbol
from src.parser.schema import ASTFunctionDeclaration, ASTNode, ASTType
from src.specialization.nodes import walk_nodes

_DECLARATIONS = {ASTType.VARIABLE_DECLARATION, ASTType.CONSTANT_DECLARATION}
_PATTERN_NAMES = {ASTType.IDENTIFIER_PATTERN, ASTType.BINDING_PATTERN, ASTType.REST_PATTERN}
_BLOCKS = {
    ASTType.IF_STATEMENT,
    ASTType.ELSE_IF_STATEMENT,
    ASTType.ELSE_STATEMENT,
    ASTType.LOOP_STATEMENT,
    ASTType.FINALLY_CLAUSE,
}
# Nodes kept outside the tree that the lowering reads in the scope of their owner.
_ATTACHED = ("junction_receiver_expression", "safe_member_access")
_NARROWINGS = ("narrow_expr", "narrow_before", "narrow_after")
_PREFIX = ".sigil.scope."


def source_name(name: str) -> str:
    """Return the name that the source gives to a local."""
    return name.removeprefix(_PREFIX).partition(".")[2] if name.startswith(_PREFIX) else name


def _needs_own_names(function: ASTNode) -> bool:
    declaration = function.value
    if isinstance(declaration, ASTFunctionDeclaration) and set(declaration.effects) - {"Blocking"}:
        return True
    pending = [function]
    while pending:
        node = pending.pop()
        if node.type in {ASTType.HANDLE_EXPRESSION, ASTType.PERFORM_EXPRESSION}:
            return True
        if node.metadata.get("local_function") and isinstance(node.value, ASTFunctionDeclaration):
            if any(parameter.default is not None for parameter in node.value.params):
                return True
        nested = node.value if isinstance(node.value, (list, tuple)) else (node.value,)
        pending.extend(child for child in (*nested, *node.children) if isinstance(child, ASTNode))
    return False


def name_locals_apart(nodes, symbols, narrows, *, has_local_defaults: bool) -> None:
    """Rename in place each local whose name another local of its function, or the module, already has.

    `narrows` reports a condition whose branches each see their own members of a junction.
    """
    if not has_local_defaults and not any(
        isinstance(symbol, (EffectSymbol, ModuleSymbol)) for symbol in symbols.values()
    ):
        return  # The module knows no effect, so nothing in it suspends.
    pending = list(nodes)
    constructor_numbers = count()
    while pending:
        node = pending.pop()
        if node.type == ASTType.CLASS_DECLARATION:
            pending.extend(node.children)
        elif node.type == ASTType.CLASS_METHOD:
            function = ASTNode(ASTType.FUNCTION_DECLARATION, node.value.fn, node.children)
            if node.value.fn.name == "new":
                # A class joins the constructors of its parents into one function, so no two of them share a name.
                _Names(symbols, narrows, constructor_numbers).function(function)
            elif _needs_own_names(function):
                _Names(symbols, narrows).function(function)
        elif isinstance(node.value, ASTFunctionDeclaration):
            if _needs_own_names(node):
                _Names(symbols, narrows).function(node)
        elif _needs_own_names(node):
            # A module variable or a field: the handler clauses of its initializer have locals.
            _Names(symbols, narrows).visit(node.children, {})


class _Names:
    def __init__(self, module_names, narrows, constructor_numbers=None):
        self.taken = set(module_names)
        self.narrows = narrows
        self.views = set()
        self.in_constructor = constructor_numbers is not None
        self.numbers = constructor_numbers or count()
        self.work = []
        self.read_by_defaults = set()

    def function(self, node):
        scope = {}
        self._parameters(node.value, scope)
        self.visit(node.children, scope)

    def visit(self, nodes, scope):
        self._visit_later(nodes, scope)
        # An explicit stack keeps source order: a declaration takes effect after its initializer.
        while self.work:
            action, *arguments = self.work.pop()
            action(*arguments)

    def _parameters(self, declaration, scope):
        # The signature fixes these names, and they are first in a function that no local precedes.
        for parameter in declaration.params:
            scope[parameter.name] = parameter.name
            self.taken.add(parameter.name)

    def _inner_parameters(self, declaration, scope):
        """Declare the parameters of a function in a body. A call binds them by position, so one can move aside."""
        for index, parameter in enumerate(declaration.params):
            if parameter.name in self.read_by_defaults:
                declaration.params[index] = replace(parameter, name=self._define(parameter.name, scope))
            else:
                scope[parameter.name] = parameter.name
                self.taken.add(parameter.name)

    def _defaults(self, declaration, scope):
        """Visit the defaults of a function in a body, where the parameters before each one hide the locals."""
        inner = dict(scope)
        for parameter in declaration.params:
            if parameter.default is not None:
                self.work.append((self._note_reads, parameter.default, set(inner.values())))
                self._visit_later([parameter.default], dict(inner))
            inner[parameter.name] = parameter.name

    def _note_reads(self, default, names):
        self.read_by_defaults.update(
            node.value for node in walk_nodes(default) if isinstance(node.value, str) and node.value in names
        )

    def _define(self, name, scope):
        if name == "_":
            return name
        unique = name
        while unique in self.taken or self.in_constructor and not unique.startswith(_PREFIX):
            unique = f"{_PREFIX}{next(self.numbers)}.{source_name(name)}"
        self.taken.add(unique)
        scope[name] = unique
        return unique

    def _refer(self, node, scope):
        node.value = scope.get(node.value, node.value)
        if isinstance(node.value, str) and node.value in self.views:
            # The view is a local, also of a junction in a module variable.
            for key in ("resolved_symbol", "resolved_receiver_symbol", "junction_receiver_symbol", "codegen_name"):
                node.metadata.pop(key, None)

    def _visit_later(self, nodes, scope):
        self.work.extend((self._visit, node, scope) for node in reversed(nodes) if isinstance(node, ASTNode))

    def _block(self, statements, scope, declare=None):
        """Visit statements in a scope of their own, which `declare` fills first."""
        inner = dict(scope)
        if declare is not None:
            declare(inner)
        self._visit_later(statements, inner)

    def _pattern(self, pattern, scope):
        names, pending = {}, [pattern]
        while pending:
            node = pending.pop()
            if node.type in _PATTERN_NAMES:
                name = str(node.value)
                # The alternatives of an `or` pattern bind the same variables.
                if name not in names:
                    names[name] = self._define(name, scope)
                node.value = names[name]
            pending.extend(child for child in reversed(node.children) if isinstance(child, ASTNode))

    def _declare(self, node, scope):
        node.value.name = self._define(node.value.name, scope)

    def _destructure(self, node, scope):
        self._pattern(node.children[1], scope)
        names = node.metadata.get("destructuring_names")
        if names is not None:
            node.metadata["destructuring_names"] = tuple(scope.get(name, name) for name in names)

    def _visit(self, node, scope):
        kind = node.type
        metadata = node.metadata
        for key in _NARROWINGS:
            if key in metadata:
                metadata[key] = [(scope.get(name, name), narrowed) for name, narrowed in metadata[key]]
        if "narrow_end" in metadata:
            metadata["narrow_end"] = [scope.get(name, name) for name in metadata["narrow_end"]]
        if "junction_callable_receiver_expression" in metadata:
            # `callables[0](1)` holds the value before its last bracket as a member access holds it before the dot.
            metadata["junction_receiver_expression"] = metadata.pop("junction_callable_receiver_expression")
        for key in _ATTACHED:
            if isinstance(metadata.get(key), ASTNode):
                self.work.append((self._visit, metadata[key], scope))
        if "assert_pattern" in metadata:
            self._pattern(metadata["assert_pattern"], dict(scope))
        if kind in _DECLARATIONS:
            self.work.append((self._declare, node, scope))
            self._visit_later(node.children, scope)
        elif kind == ASTType.DESTRUCTURING_DECLARATION:
            self.work.append((self._destructure, node, scope))
            self._visit_later(node.children[:1], scope)
        elif isinstance(node.value, ASTFunctionDeclaration):
            if kind == ASTType.FUNCTION_DECLARATION:
                self._declare(node, scope)
            self.work.append(
                (self._block, node.children, scope, lambda inner: self._inner_parameters(node.value, inner))
            )
            self._defaults(node.value, scope)
        elif kind == ASTType.CONDITIONAL_STATEMENT and self.narrows(node):
            self._narrow(node, scope)
        elif kind in _BLOCKS:
            self.work.append((self._block, node.children, scope))
            self._visit_later([node.value], scope)
        elif kind == ASTType.FOR_STATEMENT:
            start = len(node.value)

            def iterators(inner):
                for old, new in zip(node.children[:start], node.value, strict=True):
                    old.value = new.value = self._define(new.value, inner)

            self.work.append((self._block, node.children[start + 1 :], scope, iterators))
            self._visit_later(node.children[start : start + 1], scope)
        elif kind == ASTType.MATCH_ARM:
            self._block(node.children[1:], scope, lambda inner: self._pattern(node.children[0], inner))
        elif kind == ASTType.CATCH_CLAUSE:
            self._block(node.children, scope, lambda inner: self._caught(node.value, inner))
        elif kind == ASTType.TRY_STATEMENT:
            self._visit_later(node.children, scope)
            self.work.append((self._block, node.value, scope))
        elif kind == ASTType.HANDLER_CLAUSE:
            self._block(node.children, scope, lambda inner: self._clause(node, inner))
        elif kind == ASTType.CLASS_MEMBER_ACCESS:
            if isinstance(node.value, ASTNode):
                self._visit_later([node.value], scope)
            else:
                self._refer(node, scope)
            self._members(node.children, scope)
        elif kind == ASTType.SAFE_MEMBER_EXPRESSION:
            self._visit_later(node.children[:1], scope)
            access = metadata.get("safe_member_access")
            if access is None or access.children[0] is not node.children[1]:  # The access holds the same call.
                self._members(node.children[1:], scope)
        else:
            if (
                kind == ASTType.IDENTIFIER
                or kind == ASTType.CALL_EXPRESSION
                and isinstance(node.value, str)
                and (metadata.get("local_function") or isinstance(metadata.get("resolved_symbol"), VariableSymbol))
                or kind in _PATTERN_NAMES
            ):
                self._refer(node, scope)
            nested = node.value if isinstance(node.value, (list, tuple)) else (node.value,)
            self._visit_later((*nested, *node.children), scope)

    def _narrow(self, node, scope):
        """Name the view of each branch, which hides the junction that the condition tests."""
        condition = node.children[0].value
        name = str(condition.children[0].value)

        def view(inner, arm):
            arm.metadata["junction_view"] = self._define(name, inner)
            self.views.add(inner[name])

        for arm in reversed(node.children):
            self.work.append((self._block, arm.children, scope, lambda inner, arm=arm: view(inner, arm)))
        self._visit_later([condition], scope)

    def _caught(self, pattern, scope):
        if pattern is None:
            return
        if pattern.type == ASTType.IDENTIFIER:
            pattern.value = self._define(pattern.value, scope)
        else:
            self._pattern(pattern, scope)

    def _clause(self, node, scope):
        effect, operation, bindings = node.value
        node.value = type(node.value)((effect, operation, [self._define(name, scope) for name in bindings]))

    def _members(self, members, scope):
        """Visit the arguments in a chain of members; the names of the members are not variables."""
        pending = list(members)
        while pending:
            member = pending.pop()
            if member.type == ASTType.CLASS_MEMBER_ACCESS:
                pending.extend(member.children)
            elif member.type == ASTType.CALL_EXPRESSION:
                self._visit_later(member.children, scope)
            elif member.type != ASTType.IDENTIFIER:
                self._visit_later([member], scope)
