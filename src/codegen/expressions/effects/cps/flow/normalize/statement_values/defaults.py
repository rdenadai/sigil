"""Bind the arguments and the omitted defaults of a call before it."""

from src.analyzer.types import JunctionType, takes_junction
from src.parser.schema import ASTDeclaration, ASTNode, ASTType


class DefaultCPSCodegenMixin:
    def _cps_specialize_method_default(self, node, substitutions):
        copies = {}

        def clone(value, bindings):
            if isinstance(value, list):
                return [clone(item, bindings) for item in value]
            if not isinstance(value, ASTNode):
                return value
            copy_key = (id(value), tuple(sorted(bindings.items())))
            if copy_key in copies:
                return copies[copy_key]
            result = ASTNode(value.type, value.value, [], value.token, dict(value.metadata))
            copies[copy_key] = result
            result.value = clone(value.value, bindings)
            result.children = [clone(child, bindings) for child in value.children]
            nested_bindings = {
                **bindings,
                **{
                    name: self._substitute_type(kind, bindings)
                    for name, kind in value.metadata.get("default_type_substitutions", {}).items()
                },
            }
            if "bound_arguments" in result.metadata:
                result.metadata["bound_arguments"] = [
                    clone(argument, nested_bindings if omitted else bindings)
                    for argument, omitted in zip(
                        value.metadata["bound_arguments"],
                        value.metadata.get("bound_argument_defaults", [False] * len(value.metadata["bound_arguments"])),
                        strict=True,
                    )
                ]
            if "default_type_substitutions" in result.metadata:
                result.metadata["default_type_substitutions"] = {
                    name: self._substitute_type(kind, bindings)
                    for name, kind in value.metadata["default_type_substitutions"].items()
                }
            if "expanded_expression" in result.metadata:
                result.metadata["expanded_expression"] = clone(value.metadata["expanded_expression"], bindings)
            for key in ("resolved_type_arguments", "bound_argument_types"):
                if key in result.metadata:
                    result.metadata[key] = tuple(self._substitute_type(kind, bindings) for kind in result.metadata[key])
            for key in ("specialized_signature", "receiver_type", "static_receiver", "static_type"):
                if key in result.metadata:
                    result.metadata[key] = self._substitute_type(result.metadata[key], bindings)
            kind = self._node_semantic_type(value)
            if kind is not None:
                kind = self._substitute_type(kind, bindings)
                self._cps_surface_type(result, kind)
            return result

        # The function being emitted may have a type parameter with the name of one of the callee, and it applies to
        # every type that is read. The bindings alone say what the names in the copied nodes mean.
        previous = self._type_substitutions
        bindings = {name: self._substitute_type(kind, previous) for name, kind in substitutions.items()}
        self._type_substitutions = {}
        try:
            return clone(node, bindings)
        finally:
            self._type_substitutions = previous

    def _cps_normalize_method_defaults(self, statement, expression, position):
        member = expression.children[0] if self._cps_method_call(expression) else expression
        if member is expression and not self._cps_staged_default(expression):
            return None
        signature = member.metadata.get("specialized_signature")
        omitted = member.metadata.get("bound_argument_defaults", ())
        arguments = member.metadata.get("bound_arguments", ())
        names = member.metadata.get("bound_argument_names") or getattr(signature, "parameter_names", ())
        kinds = member.metadata.get("bound_argument_types") or getattr(signature, "parameters", ())
        indices = member.metadata.get("bound_argument_source_indices", ())
        if (
            not arguments
            or len(arguments) != len(omitted)
            or len(arguments) != len(names)
            or len(arguments) != len(kinds)
            or len(indices)
            != sum(
                len(self._node_semantic_type(child).elements) if child.type == ASTType.SPREAD_EXPRESSION else 1
                for child in member.children
            )
            or not (
                any(
                    used and not self._cps_cleanup_expression_is_synchronous(argument)
                    for argument, used in zip(arguments, omitted, strict=True)
                )
                or any(not self._handle_computation_is_pure(child) for child in member.children)
            )
        ):
            return None
        distributed = {
            index
            for index, (argument, kind) in enumerate(zip(arguments, kinds, strict=True))
            if isinstance(self._node_semantic_type(argument), JunctionType) and not takes_junction(kind)
        }
        if distributed:
            # The call runs once for each member of the argument, which has to stay a junction.
            kinds = [
                self._node_semantic_type(argument) if index in distributed else kind
                for index, (argument, kind) in enumerate(zip(arguments, kinds, strict=True))
            ]
        renamed = {"self": expression.value} if member is not expression else {}
        identifiers = [None] * len(arguments)
        bindings = []
        source_offset = 0
        ordered = []
        for source in member.children:
            if source.type != ASTType.SPREAD_EXPRESSION:
                ordered.append((indices[source_offset], None))
                source_offset += 1
                continue
            tuple_type = self._node_semantic_type(source)
            spread_indices = indices[source_offset : source_offset + len(tuple_type.elements)]
            ordered.append((spread_indices, source.children[0]))
            source_offset += len(tuple_type.elements)
        ordered.extend((index, None) for index, used in enumerate(omitted) if used)
        for index, spread_source in ordered:
            if spread_source is not None:
                name = f".sigil.effect.method.spread.{position}.{len(bindings)}"
                reference = ASTNode(ASTType.IDENTIFIER, name, token=spread_source.token)
                binding = ASTNode(ASTType.VARIABLE_DECLARATION, ASTDeclaration(name, None), [spread_source])
                for item in (reference, binding):
                    self._synthetic_node_types[self._keep_synthetic_node(item)] = self._node_semantic_type(
                        spread_source
                    )
                    self._analysis["node_types"][self._keep_synthetic_node(item)] = self._node_semantic_type(
                        spread_source
                    )
                bindings.extend(self._cps_stage_binding(binding, name))
                projected, references = self._cps_method_spread_bindings(reference, index, kinds, name)
                for element_index, identifier in zip(index, references, strict=True):
                    identifiers[element_index] = identifier
                    renamed[names[element_index]] = identifier.value
                bindings.extend(projected)
                continue
            argument = arguments[index]
            if omitted[index]:
                argument = self._rename_parent_parameter(argument, renamed)
                substitutions = member.metadata.get("default_type_substitutions", {})
                if substitutions:
                    substitutions = {
                        name: self._substitute_type(kind, self._type_substitutions)
                        for name, kind in substitutions.items()
                    }
                    argument = self._cps_specialize_method_default(argument, substitutions)
            kind = kinds[index]
            if self._type_substitutions:
                kind = self._substitute_type(kind, self._type_substitutions)
            if not self._cps_supported_operation_result(kind):
                return None
            name = f".sigil.effect.method.default.{position}.{index}"
            identifier = ASTNode(ASTType.IDENTIFIER, name, token=argument.token)
            binding = ASTNode(ASTType.VARIABLE_DECLARATION, ASTDeclaration(name, None), [argument], argument.token)
            for item in (identifier, binding):
                self._cps_surface_type(item, kind)
            bindings.extend(self._cps_stage_binding(binding, f"{position}.argument.{index}"))
            identifiers[index] = identifier
            renamed[names[index]] = name
        metadata = {
            **member.metadata,
            "bound_arguments": identifiers,
            "bound_argument_defaults": [False] * len(identifiers),
            "bound_argument_source_indices": list(range(len(identifiers))),
        }
        operands = identifiers
        if distributed or "junction_member_plan" in expression.metadata:
            # The order of the arguments in the source gives the order of the results.
            order = [item for index, _ in ordered for item in (index if isinstance(index, (list, tuple)) else (index,))]
            operands = [identifiers[index] for index in order]
            metadata["bound_argument_source_indices"] = metadata["junction_source_indices"] = order
            metadata["junction_bound_arguments"] = identifiers
        rebound = ASTNode(member.type, member.value, operands, member.token, metadata)
        returned = rebound
        if member is not expression:
            returned = self._cps_rebuild(expression, children=[rebound])
        for item in (rebound, returned):
            self._cps_surface_type(item, self._node_semantic_type(expression))
        children = (
            [statement.children[0], returned]
            if statement.type == ASTType.ASSIGNMENT_EXPRESSION
            else [returned, *statement.children[1:]]
        )
        rewritten = ASTNode(statement.type, statement.value, children, statement.token, dict(statement.metadata))
        if statement.type in {ASTType.VARIABLE_DECLARATION, ASTType.CONSTANT_DECLARATION}:
            self._cps_surface_type(rewritten, self._node_semantic_type(statement))
        return [*bindings, rewritten]
