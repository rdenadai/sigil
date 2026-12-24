"""The constructor of a class that extends others and does not declare `new`.

It is written into the class as `fn new(a: A, b: B): super(a=a, b=b)`, so every later stage reads it as source.
"""

from typing import Any

from src.analyzer.base import AnalyzerBase
from src.analyzer.symbols import ClassSymbol, FunctionSymbol
from src.analyzer.types import FunctionType, OptionType, SemanticType
from src.lexer.token import TokenAnnotationTypes
from src.parser.schema import ASTClassMethod, ASTFunctionDeclaration, ASTNode, ASTType, ASTTypeValue


def _declared_constructor(symbol: ClassSymbol) -> ASTNode | None:
    return next(
        (
            member
            for member in getattr(symbol.declaration, "children", ())
            if member.type == ASTType.CLASS_METHOD and member.value.fn.name == "new"
        ),
        None,
    )


class ConstructorAnalyzerMixin(AnalyzerBase):
    def declared_classes(self) -> list[tuple[ClassSymbol, ASTNode]]:
        """Return the classes that the module declares."""
        nodes = map(self._decorated_declaration, self._ast.get("body", []))  # type: ignore[attr-defined]
        found = [
            (self.current_scope.lookup(node.value), node) for node in nodes if node.type == ASTType.CLASS_DECLARATION
        ]
        return [(symbol, node) for symbol, node in found if isinstance(symbol, ClassSymbol)]

    def _add_implicit_constructors(self) -> None:
        """Give a constructor to each class of the module whose bases have one and that declares none."""
        classes = [
            (symbol, node)
            for symbol, node in self.declared_classes()
            if symbol.bases and _declared_constructor(symbol) is None
        ]
        # A base has a shorter resolution order, so its own implicit constructor exists by then.
        for symbol, node in sorted(classes, key=lambda item: len(item[0].mro)):
            constructors = self._base_constructors(symbol)
            if constructors and self._unset_field(symbol) is None:
                node.children.append(self._implicit_constructor(symbol, node, constructors))

    def _base_constructors(self, symbol: ClassSymbol) -> list[tuple[str, ClassSymbol, ASTNode]]:
        """Return the constructors that `super(...)` passes values to: of the one base, or of the whole order."""
        found = []
        for name in symbol.mro[1:]:
            owner = symbol.owner(name)
            constructor = _declared_constructor(owner) if owner is not None else None
            if owner is None or constructor is None:
                continue
            if len(symbol.bases) == 1:
                return [(name, owner, constructor)]
            # An implicit constructor only passes on the values of the ones that follow it.
            if not constructor.metadata.get("implicit_constructor"):
                found.append((name, owner, constructor))
        return found

    def _unset_field(self, symbol: ClassSymbol) -> str | None:
        """Return a field that no initializer and no constructor sets, if the class has one."""
        seen = set()
        for name in symbol.mro or (symbol.name,):
            owner = symbol.owner(name)
            if not isinstance(owner, ClassSymbol):
                continue
            for member in getattr(owner.declaration, "children", ()):
                if member.type != ASTType.CLASS_ATTRIBUTE or member.value.name in seen:
                    continue
                seen.add(member.value.name)
                value = member.children[0]
                missing = value.type == ASTType.NONE_LITERAL and value.token is None
                if missing and _declared_constructor(owner) is None:
                    with self._class_scope(owner):  # type: ignore[attr-defined]
                        kind = self._attribute_type(member)  # type: ignore[attr-defined]
                    if not isinstance(kind, OptionType):
                        return str(member.value.name)
        return None

    def _implicit_constructor(
        self, symbol: ClassSymbol, node: ASTNode, constructors: list[tuple[str, ClassSymbol, ASTNode]]
    ) -> ASTNode:
        required: dict[str, SemanticType] = {}
        owners: dict[str, str] = {}
        effects: set[str] = set()
        repeated = None
        for name, owner, constructor in constructors:
            function = constructor.value.fn
            parameters = [parameter for parameter in function.params if parameter.name != "self"]
            effects |= self._constructor_user_effects(owner, function)
            for parameter, kind in zip(
                parameters, self._constructor_types(symbol, name, owner, parameters), strict=True
            ):
                if parameter.name in owners:
                    repeated = parameter.name, owners[parameter.name], name
                owners[parameter.name] = name
                if parameter.default is None:
                    required[parameter.name] = kind
        if repeated is not None and required:
            parameter_name, first, second = repeated
            self._raise_error(
                f"Class '{symbol.name}' cannot combine the constructors of '{first}' and '{second}': "
                f"both take '{parameter_name}'",
                node,
                code="E0378",
                help="Give the parameters different names, so that a value reaches one constructor",
            )
        arguments = [
            ASTNode(ASTType.NAMED_ARGUMENT, name, [ASTNode(ASTType.IDENTIFIER, name, token=node.token)], node.token)
            for name in required
        ]
        # Without `super(...)` the chain takes the defaults, which can repeat a name.
        body = [] if repeated is not None else [ASTNode(ASTType.CALL_EXPRESSION, "super", arguments, node.token)]
        function = ASTFunctionDeclaration(
            "new",
            [
                ASTTypeValue(
                    name,
                    TokenAnnotationTypes.OBJECT,
                    declared_type=ASTNode(ASTType.IDENTIFIER, kind, token=node.token),
                    has_annotation=True,
                )
                for name, kind in required.items()
            ],
            TokenAnnotationTypes.NONE,
            effects=tuple(sorted(effects)),
        )
        return ASTNode(
            ASTType.CLASS_METHOD,
            ASTClassMethod(function, is_static=False, is_pub=all(item.value.is_pub for *_, item in constructors)),
            body,
            node.token,
            {"implicit_constructor": True},
        )

    def _constructor_types(
        self, symbol: ClassSymbol, name: str, owner: ClassSymbol, parameters: list[Any]
    ) -> list[SemanticType]:
        """Resolve the parameters of a base constructor where the base is declared, for the class that extends it."""
        analyzed = owner.methods.get("new")
        if isinstance(analyzed, FunctionSymbol) and isinstance(analyzed.type, FunctionType):
            types = dict(zip(analyzed.type.parameter_names, analyzed.type.parameters, strict=True))
            kinds = [types[parameter.name] for parameter in parameters]
        else:
            with self._class_scope(owner):  # type: ignore[attr-defined]
                kinds = [
                    self._type_from_ast(parameter.declared_type)
                    if parameter.declared_type is not None
                    else self._annotation_type(parameter.value, parameter.type_name)
                    for parameter in parameters
                ]
        bindings = self._base_type_bindings(symbol, name)  # type: ignore[attr-defined]
        return [self._substitute_type(kind, bindings) for kind in kinds]  # type: ignore[attr-defined]

    def _constructor_user_effects(self, owner: ClassSymbol, function: ASTFunctionDeclaration) -> frozenset[str]:
        """Return the user effects of a base constructor and of its defaults, which the implicit one declares."""
        analyzed = owner.methods.get("new")
        if isinstance(analyzed, FunctionSymbol) and isinstance(analyzed.type, FunctionType):
            effects = analyzed.type.effects.union(*analyzed.type.default_effects)
        else:
            effects = self._canonical_effects(function.effects).union(  # type: ignore[attr-defined]
                *(
                    self._pending_initializer_effects(parameter.default)  # type: ignore[attr-defined]
                    for parameter in function.params
                    if parameter.default is not None
                )
            )
        return effects - {"Blocking"}


__all__ = ["ConstructorAnalyzerMixin"]
