"""Lower the statements that read a junction by its members: a condition that narrows one, and a loop over one."""

from src.analyzer.types import BOOL, INT64, JunctionType, RangeType
from src.lexer.token import TokenOperator
from src.parser.schema import ASTDeclaration, ASTNode, ASTType


class JunctionCPSCodegenMixin:
    def _cps_distributes(self, node):
        """Report an `and` or `or` of junctions, which evaluates both operands and combines their members."""
        return any(isinstance(self._node_semantic_type(child), JunctionType) for child in node.children)

    def _cps_condition_type(self, kind):
        return kind == BOOL or isinstance(kind, JunctionType)

    def _cps_collapsed(self, condition):
        """Return a condition of the type `bool`, which may be a junction of them in the source."""
        if not isinstance(self._node_semantic_type(condition), JunctionType):
            return condition
        collapsed = ASTNode(
            ASTType.CAST_EXPRESSION, children=[condition], token=condition.token, metadata={"implicit_conversion": True}
        )
        self._cps_surface_type(collapsed, BOOL)
        return collapsed

    def _cps_junction_part(self, source, kind, part, *operands):
        """Return an expression that reads `source` as `part` says. See `_emit_junction_index`."""
        node = ASTNode(ASTType.INDEX_EXPRESSION, None, [source, *operands], source.token, {"junction_part": part})
        self._cps_surface_type(node, kind)
        return node

    def _cps_surface_narrowing(self, statement):
        """Lower `if values > limit` that suspends, whose branches read `values` as the members that go there.

        Each branch declares its view under the name that `name_locals_apart` gave it.
        """
        arms = statement.children
        if "junction_view" not in arms[0].metadata:
            return None
        condition, prefix = arms[0].value, []
        kind = self._node_semantic_type(condition.children[0])
        source, limit = (self._cps_surface_bind(child, prefix) for child in condition.children)
        mask = self._cps_surface_bind(self._cps_rebuild(condition, children=[source, limit]), prefix)
        branches = []
        for part, arm in zip(("passed", "failed"), arms, strict=False):
            view = ASTNode(
                ASTType.VARIABLE_DECLARATION,
                ASTDeclaration(arm.metadata["junction_view"], None),
                [self._cps_junction_part(source, kind, part, mask)],
                arm.token,
            )
            self._cps_surface_type(view, kind)
            value = self._cps_collapsed(mask) if part == "passed" else arm.value
            branches.append(ASTNode(arm.type, value, [view, *arm.children], arm.token))
        return [*prefix, self._cps_rebuild(statement, children=branches)]

    def _cps_normalize_junction_loop(self, statement, body, position):
        """Lower a loop over a junction to one over its indexes, where each step reads a junction of one member."""
        item, iterable = statement.children[:2]
        kind = self._node_semantic_type(iterable)
        stages = []

        def bind(name, expression, kind):
            identifier = ASTNode(ASTType.IDENTIFIER, f".sigil.effect.{name}.{position}", token=statement.token)
            binding = ASTNode(ASTType.VARIABLE_DECLARATION, ASTDeclaration(identifier.value, None), [expression])
            for node in (identifier, binding):
                self._cps_surface_type(node, kind)
            stages.extend(self._cps_stage_binding(binding, f"{position}.{name}"))
            return identifier

        source = bind("junction", iterable, kind)
        size = bind("size", self._cps_junction_part(source, INT64, "size"), INT64)
        first = ASTNode(ASTType.INTEGER_LITERAL, "0", token=statement.token)
        index = ASTNode(ASTType.IDENTIFIER, f".sigil.effect.index.{position}", token=statement.token)
        for node in (first, index):
            self._cps_surface_type(node, INT64)
        indexes = ASTNode(ASTType.RANGE_EXPRESSION, TokenOperator.RANGE, [first, size], statement.token)
        self._cps_surface_type(indexes, RangeType(INT64))
        if item.value != "_":
            member = ASTNode(ASTType.INDEX_EXPRESSION, None, [source, index], statement.token)
            declared = ASTNode(ASTType.VARIABLE_DECLARATION, ASTDeclaration(str(item.value), None), [member])
            for node in (member, declared):
                self._cps_surface_type(node, kind)
            body = [declared, *body]
        loop = ASTNode(ASTType.FOR_STATEMENT, [index], [index, indexes, *body], statement.token)
        return [*stages, loop]
