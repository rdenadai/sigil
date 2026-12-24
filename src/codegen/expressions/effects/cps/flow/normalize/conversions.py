"""Split a statement that both suspends and converts its value: the value, then the conversion."""

from src.analyzer.types import NONE, FunctionType, JunctionType, OptionType, PrimitiveType, TypeParameterType
from src.parser.schema import ASTDeclaration, ASTNode, ASTType

_CHOICES = {ASTType.COALESCE_EXPRESSION, ASTType.MATCH_EXPRESSION, ASTType.TERNARY_EXPRESSION}
_FUNCTIONS = {ASTType.LAMBDA_EXPRESSION, ASTType.MATCH_EXPRESSION, ASTType.TERNARY_EXPRESSION}
_DECLARATIONS = {ASTType.CONSTANT_DECLARATION, ASTType.VARIABLE_DECLARATION}


def _payload(kind):
    return kind.inner if isinstance(kind, OptionType) else kind


class ConversionCPSCodegenMixin:
    def _cps_value_type(self, node):
        kind = self._node_semantic_type(node)
        return self._substitute_type(kind, self._type_substitutions) if self._type_substitutions else kind

    def _cps_converts_in_place(self, target, source, *, chosen=False):
        """Report whether a stage may put a `source` where a `target` goes: the two are equal, or it widens a payload.

        Every other conversion is the work of a declaration, as in ordinary code.
        """
        return (
            source is None
            or target is None
            or source == target
            or not chosen
            and (
                isinstance(target, JunctionType)
                or _payload(source) == _payload(target)
                or isinstance(_payload(source), PrimitiveType)
                and isinstance(_payload(target), PrimitiveType)
            )
            or isinstance(source, (FunctionType, TypeParameterType))
            or NONE in {source, target}
            or self._has_unknown(source)
            or self._has_unknown(target)
        )

    def _cps_stage_conversion(self, statement, position):
        """Return the statements that evaluate the value and then convert it, or None when it needs no conversion.

        The last one is ordinary code: it declares a local of the target type, or stores the local with the value.
        """
        if statement.type in _DECLARATIONS:
            value, target = statement.children[0], self._cps_value_type(statement)
        elif statement.type == ASTType.ASSIGNMENT_EXPRESSION:
            value, target = statement.children[1], self._cps_value_type(statement.children[0])
        elif statement.type == ASTType.RETURN_STATEMENT and statement.children:
            value, target = statement.children[0], self._cps_normalizing_return_type
        else:
            return None
        source = self._cps_value_type(value)
        # A lambda, and a function by its name, get the type of their place from a declaration.
        written = statement.type == ASTType.RETURN_STATEMENT and (value.type in _FUNCTIONS or source != target)
        if isinstance(source, FunctionType) and written and isinstance(target, FunctionType):
            stages = []
            value = self._cps_bind_conversion(value, target, f".sigil.effect.function.{position}", stages)
            return [*stages, self._cps_rebuild(statement, children=[value])]
        # The arms of a choice give different values: convert the one that it chose.
        if self._cps_converts_in_place(target, source, chosen=value.type in _CHOICES):
            return None
        stages = []
        if not self._handle_computation_is_pure(value):
            value = self._cps_bind_conversion(value, source, f".sigil.effect.value.{position}", stages)
        elif statement.type != ASTType.RETURN_STATEMENT:
            return None
        if statement.type == ASTType.RETURN_STATEMENT:
            value = self._cps_bind_conversion(value, target, f".sigil.effect.converted.{position}", stages)
        children = [statement.children[0], value] if statement.type == ASTType.ASSIGNMENT_EXPRESSION else [value]
        return [*stages, self._cps_rebuild(statement, children=children)]

    def _cps_bind_conversion(self, value, kind, name, stages):
        identifier = ASTNode(ASTType.IDENTIFIER, name, token=value.token)
        binding = ASTNode(ASTType.VARIABLE_DECLARATION, ASTDeclaration(name, None), [value], value.token)
        for item in (identifier, binding):
            self._cps_surface_type(item, kind)
        stages.extend(self._cps_stage_binding(binding, name))
        return identifier
