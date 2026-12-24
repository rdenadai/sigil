"""CPS entry for a constructor that suspends while initializing a field."""

from dataclasses import replace

from llvmlite import ir

from src.analyzer.symbols import ClassSymbol, VariableSymbol
from src.analyzer.types import NONE, ClassType, FunctionType
from src.codegen.contracts import split_contract
from src.parser.schema import ASTClassMethod, ASTDeclaration, ASTFunctionDeclaration, ASTNode, ASTType, ASTTypeValue


class ConstructorCPSCodegenMixin:
    def _rename_parent_parameter(self, node, renamed):
        if node.type == ASTType.LAMBDA_EXPRESSION:
            renamed = {
                name: value for name, value in renamed.items() if name not in {p.name for p in node.value.params}
            }
        if node.type == ASTType.CLASS_MEMBER_ACCESS:
            value = renamed.get(node.value, node.value)

            def rename_member(member):
                if member.type == ASTType.CALL_EXPRESSION:
                    return self._rename_parent_parameter(member, renamed)
                if member.type != ASTType.CLASS_MEMBER_ACCESS:
                    return member
                children = [rename_member(child) for child in member.children]
                if all(child is original for child, original in zip(children, member.children, strict=True)):
                    return member
                result = ASTNode(member.type, member.value, children, member.token, dict(member.metadata))
                semantic_type = self._node_semantic_type(member)
                if semantic_type is not None:
                    self._synthetic_node_types[self._keep_synthetic_node(result)] = semantic_type
                    self._analysis["node_types"][self._keep_synthetic_node(result)] = semantic_type
                return result

            children = [rename_member(child) for child in node.children]
            if value == node.value and all(child is original for child, original in zip(children, node.children)):
                return node
            result = ASTNode(node.type, value, children, node.token, dict(node.metadata))
            semantic_type = self._node_semantic_type(node)
            if semantic_type is not None:
                self._synthetic_node_types[self._keep_synthetic_node(result)] = semantic_type
                self._analysis["node_types"][self._keep_synthetic_node(result)] = semantic_type
            return result
        if node.type == ASTType.IDENTIFIER or (
            node.type == ASTType.CALL_EXPRESSION and isinstance(node.metadata.get("resolved_symbol"), VariableSymbol)
        ):
            value = renamed.get(node.value, node.value)
        elif isinstance(node.value, ASTNode):
            value = self._rename_parent_parameter(node.value, renamed)
        elif isinstance(node.value, list):
            value = [
                self._rename_parent_parameter(item, renamed) if isinstance(item, ASTNode) else item
                for item in node.value
            ]
        else:
            value = node.value
        children = [
            self._rename_parent_parameter(child, renamed) if isinstance(child, ASTNode) else child
            for child in node.children
        ]
        if value == node.value and all(
            child is original for child, original in zip(children, node.children, strict=True)
        ):
            return node
        metadata = dict(node.metadata)
        if "bound_arguments" in metadata:
            bound = list(metadata["bound_arguments"])
            indices = metadata.get("bound_argument_source_indices", ())
            if len(indices) == len(children):
                for index, child in zip(indices, children, strict=True):
                    bound[index] = child.children[0] if child.type == ASTType.NAMED_ARGUMENT else child
            metadata["bound_arguments"] = bound
        result = ASTNode(node.type, value, children, node.token, metadata)
        semantic_type = self._node_semantic_type(node)
        if semantic_type is not None:
            self._synthetic_node_types[self._keep_synthetic_node(result)] = semantic_type
            self._analysis["node_types"][self._keep_synthetic_node(result)] = semantic_type
        return result

    def _constructor_effects(self, symbol):
        constructor = symbol.methods.get("new")
        effects = (constructor.type.effects if constructor is not None else frozenset()) | frozenset(
            effect
            for field in self._class_layout_attributes(symbol.name, symbol).values()
            for effect in field.initializer_effects
        )
        if constructor is None:
            for owner in symbol.mro[1:]:
                base = self._class_mro_symbol(symbol, owner)
                inherited = base.methods.get("new") if base is not None else None
                if inherited is not None:
                    effects |= inherited.type.effects
                    effects |= frozenset().union(*inherited.type.default_effects)
        return effects

    def _runtime_cps_constructor_signature(self, node):
        if node.type != ASTType.CALL_EXPRESSION:
            return None
        symbol = node.metadata.get("resolved_symbol") or self._analysis["symbols"].get(str(node.value))
        if not isinstance(symbol, ClassSymbol):
            return None
        constructor = symbol.methods.get("new")
        if not self._constructor_effects(symbol) - {"Blocking"}:
            return None
        class_name = symbol.codegen_name or symbol.name
        type_arguments = tuple(
            self._substitute_type(argument, self._type_substitutions)
            for argument in node.metadata.get("resolved_type_arguments", ())
        )
        if type_arguments:
            class_name = self._specialized_class_name(class_name, type_arguments)
        name = f"{class_name}.new"
        factory = self.module.globals.get(name)
        if not isinstance(factory, ir.Function):
            return None
        if factory.function_type.return_type != self._effect_outcome_type(ClassType(class_name)):
            return None
        returned = self._substitute_type(self._node_semantic_type(node), self._type_substitutions)
        parameters = dict(zip(symbol.type_parameters, type_arguments, strict=True))
        return (
            replace(
                self._substitute_type(constructor.type, parameters),
                returns=returned,
                effects=self._constructor_effects(symbol),
            )
            if constructor is not None
            else FunctionType("fn", (), returned, effects=self._constructor_effects(symbol))
        )

    def _emit_cps_implicit_constructor(self, class_name, class_type, symbol):
        signature = FunctionType("fn", (), NONE, effects=self._constructor_effects(symbol))
        declaration = ASTFunctionDeclaration("new", [], None)
        source = ASTNode(ASTType.CLASS_METHOD, ASTClassMethod(declaration, False, False))
        function = ir.Function(
            self.module,
            ir.FunctionType(self._effect_outcome_type(ClassType(class_name)), (class_type.as_pointer(),)),
            name=f"{class_name}.__construct",
        )
        previous_class = getattr(self, "_current_class", None)
        self._current_class = symbol.name
        try:
            if not self._emit_cps_constructor_entry(source, function, signature, symbol.name, class_name):
                raise self._error("Continuation lowering requires supported class field initializers")
        finally:
            self._current_class = previous_class
        self._emit_constructor_factory(class_name, class_type, function, ())

    def _cps_specialize_constructor(self, constructor, bindings):
        """Copy the constructor of a generic base with its type arguments, to lower it as a part of a subclass."""
        return replace(
            constructor,
            type=replace(
                self._substitute_type(constructor.type, bindings),
                defaults=tuple(
                    default and self._cps_specialize_method_default(default, bindings)
                    for default in constructor.type.defaults
                ),
            ),
            declaration=self._cps_specialize_method_default(constructor.declaration, bindings),
        )

    def _emit_cps_constructor_entry(self, node, function, signature, class_name, layout_name):
        declaration = node.value.fn
        class_symbol = self._analysis["symbols"][self._class_source_name(class_name)]
        contract, node = split_contract(node)
        explicit_super = (
            node.children[0]
            if node.children and node.children[0].type == ASTType.CALL_EXPRESSION and node.children[0].value == "super"
            else None
        )
        pooled = (
            dict(
                zip(
                    explicit_super.metadata.get("bound_argument_names", ()),
                    explicit_super.metadata.get("bound_arguments", ()),
                    strict=True,
                )
            )
            if explicit_super is not None and len(class_symbol.bases) > 1
            else None
        )
        pooled_bindings = []
        if pooled is not None:
            for index, supplied in enumerate(explicit_super.children):
                if supplied.type != ASTType.NAMED_ARGUMENT or len(supplied.children) != 1:
                    return False
                argument = supplied.children[0]
                kind = self._node_semantic_type(argument)
                if kind is None or not self._cps_supported_operation_result(kind):
                    return False
                name = f".sigil.constructor.argument.{index}"
                identifier = ASTNode(ASTType.IDENTIFIER, name, token=argument.token)
                binding = ASTNode(ASTType.VARIABLE_DECLARATION, ASTDeclaration(name, None), [argument])
                for item in (identifier, binding):
                    self._synthetic_node_types[self._keep_synthetic_node(item)] = kind
                    self._analysis["node_types"][self._keep_synthetic_node(item)] = kind
                pooled_bindings.append(binding)
                pooled[str(supplied.value)] = identifier
        parent_constructor = None
        parent_bindings = []
        parent_statements = []
        later_groups = []
        later_super_arguments = {}
        taken: set[str] = set()
        parent_super_bindings = []
        staged_parent_arguments = {}
        inlined_owners = set()
        renamed = {}
        base_bindings = self._mro_substitutions(layout_name, self._class_type_substitutions.get(layout_name, {}))
        for owner_index, owner in enumerate(class_symbol.mro[1:], start=1):
            base = self._class_mro_symbol(class_symbol, owner)
            constructor = base.methods.get("new") if base is not None else None
            if constructor is not None and (bindings := base_bindings.get(owner)):
                constructor = self._cps_specialize_constructor(constructor, bindings)
            if parent_constructor is None:
                parent_constructor = constructor
            if constructor is None:
                continue
            # A supplied value goes to the first constructor that has a parameter of its name.
            taken_before = set(taken)
            if owner_index > 1:
                taken.update(constructor.type.parameter_names)
            constructor_source = ASTNode(
                ASTType.FUNCTION_DECLARATION, constructor.declaration.value.fn, constructor.declaration.children
            )
            if constructor.declaration.metadata.get("requires") and constructor.type.effects - {"Blocking"}:
                return False
            performs = self._function_has_perform(constructor_source) or self._function_has_indirect_effect(
                constructor.declaration
            )
            effectful_default = any(
                default is not None
                and parameter not in (pooled or {})
                and not self._cps_cleanup_expression_is_synchronous(default)
                for parameter, default in zip(constructor.type.parameter_names, constructor.type.defaults, strict=True)
            )
            if owner_index > 1 and (
                inlined_owners or constructor.type.effects - {"Blocking"} and performs or effectful_default
            ):
                has_receiver = bool(constructor.type.parameter_names and constructor.type.parameter_names[0] == "self")
                parent_super = (
                    parent_statements[0]
                    if parent_statements
                    and parent_statements[0].type == ASTType.CALL_EXPRESSION
                    and parent_statements[0].value == "super"
                    else None
                )
                parent_arguments = {}
                if parent_super is not None:
                    names = parent_super.metadata.get("bound_argument_names", ())
                    values = parent_super.metadata.get("bound_arguments", ())
                    omitted = parent_super.metadata.get("bound_argument_defaults", [False] * len(names))
                    parent_arguments = {
                        name: value
                        for name, value, defaulted in zip(names, values, omitted, strict=False)
                        if not defaulted
                    }
                    if not parent_super_bindings and not staged_parent_arguments:
                        indices = parent_super.metadata.get("bound_argument_source_indices", ())
                        if len(indices) != len(parent_super.children):
                            return False
                        for index, (supplied, position) in enumerate(zip(parent_super.children, indices, strict=True)):
                            if position >= len(names):
                                return False
                            argument = supplied.children[0] if supplied.type == ASTType.NAMED_ARGUMENT else supplied
                            argument = self._rename_parent_parameter(argument, renamed)
                            kind = self._node_semantic_type(argument)
                            if kind is None or not self._cps_supported_operation_result(kind):
                                return False
                            local_name = f".sigil.constructor.parent.super.{index}"
                            identifier = ASTNode(ASTType.IDENTIFIER, local_name, token=argument.token)
                            binding = ASTNode(
                                ASTType.VARIABLE_DECLARATION, ASTDeclaration(local_name, None), [argument]
                            )
                            for item in (identifier, binding):
                                self._synthetic_node_types[self._keep_synthetic_node(item)] = kind
                                self._analysis["node_types"][self._keep_synthetic_node(item)] = kind
                            parent_super_bindings.append(binding)
                            staged_parent_arguments[names[position]] = identifier
                    parent_arguments.update(staged_parent_arguments)
                owner_super = (
                    constructor.declaration.children[0]
                    if constructor.declaration.children
                    and constructor.declaration.children[0].type == ASTType.CALL_EXPRESSION
                    and constructor.declaration.children[0].value == "super"
                    else None
                )
                owner_body = (
                    constructor.declaration.children[1:]
                    if owner_super is not None
                    else constructor.declaration.children
                )
                if any(
                    statement.type
                    not in {
                        ASTType.ASSIGNMENT_EXPRESSION,
                        ASTType.CONDITIONAL_STATEMENT,
                        ASTType.FOR_STATEMENT,
                        ASTType.LOOP_STATEMENT,
                        ASTType.MATCH_STATEMENT,
                        ASTType.TRY_STATEMENT,
                        ASTType.PERFORM_EXPRESSION,
                        ASTType.ASSERT_STATEMENT,
                        ASTType.VARIABLE_DECLARATION,
                        ASTType.CONSTANT_DECLARATION,
                        ASTType.CALL_EXPRESSION,
                        ASTType.CLASS_MEMBER_ACCESS,
                        ASTType.SAFE_MEMBER_EXPRESSION,
                    }
                    or statement.type == ASTType.CALL_EXPRESSION
                    and statement.value == "super"
                    for statement in owner_body
                ):
                    return False
                if any(
                    child.type == ASTType.CALL_EXPRESSION and child.value == "super"
                    for preceding_index, preceding in enumerate(class_symbol.mro[1:owner_index], start=1)
                    if preceding_index not in inlined_owners
                    if (previous := self._class_mro_symbol(class_symbol, preceding)) is not None
                    and (previous_constructor := previous.methods.get("new")) is not None
                    for child in previous_constructor.declaration.children
                    if preceding != class_symbol.mro[1] or not parent_statements
                ):
                    return False
                later_renamed = {}
                later_bindings = []
                for parameter, parameter_type, default in zip(
                    constructor.type.parameter_names[int(has_receiver) :],
                    constructor.type.parameters[int(has_receiver) :],
                    constructor.type.defaults[int(has_receiver) :],
                    strict=True,
                ):
                    supplied_values = {} if parameter in taken_before else {**parent_arguments, **(pooled or {})}
                    argument = later_super_arguments.pop(parameter, supplied_values.get(parameter, default))
                    if argument is None or (
                        not self._cps_cleanup_expression_is_synchronous(argument)
                        and (
                            argument.type != ASTType.PERFORM_EXPRESSION
                            and self._cps_effectful_call(argument) is None
                            and self._cps_normalized_operands(argument) is None
                            or parameter in (pooled or {})
                            or parameter in parent_arguments
                        )
                    ):
                        return False
                    if renamed:
                        argument = self._rename_parent_parameter(argument, renamed)
                    argument = self._rename_parent_parameter(argument, later_renamed)
                    local_name = f".sigil.constructor.{owner_index}.{parameter}"
                    binding = ASTNode(ASTType.VARIABLE_DECLARATION, ASTDeclaration(local_name, None), [argument])
                    self._synthetic_node_types[self._keep_synthetic_node(binding)] = parameter_type
                    self._analysis["node_types"][self._keep_synthetic_node(binding)] = parameter_type
                    later_bindings.append(binding)
                    later_renamed[parameter] = local_name
                if any(
                    child.type in {ASTType.FUNCTION_DECLARATION, ASTType.LAMBDA_EXPRESSION}
                    or child.type in {ASTType.VARIABLE_DECLARATION, ASTType.CONSTANT_DECLARATION}
                    and child.value.name in later_renamed
                    or child.type in {ASTType.VARIABLE_DECLARATION, ASTType.CONSTANT_DECLARATION}
                    and child.value.name in {parameter.name for parameter in declaration.params}
                    for child in self._nodes(owner_body)
                ):
                    return False
                if owner_super is not None:
                    names = owner_super.metadata.get("bound_argument_names", ())
                    indices = owner_super.metadata.get("bound_argument_source_indices", ())
                    if len(indices) != len(owner_super.children):
                        return False
                    for argument_index, (supplied, position) in enumerate(
                        zip(owner_super.children, indices, strict=True)
                    ):
                        argument = supplied.children[0] if supplied.type == ASTType.NAMED_ARGUMENT else supplied
                        if position >= len(names):
                            return False
                        argument = self._rename_parent_parameter(argument, later_renamed)
                        kind = self._node_semantic_type(argument)
                        if kind is None or not self._cps_supported_operation_result(kind):
                            return False
                        local_name = f".sigil.constructor.{owner_index}.super.{argument_index}"
                        identifier = ASTNode(ASTType.IDENTIFIER, local_name, token=argument.token)
                        binding = ASTNode(ASTType.VARIABLE_DECLARATION, ASTDeclaration(local_name, None), [argument])
                        for item in (identifier, binding):
                            self._synthetic_node_types[self._keep_synthetic_node(item)] = kind
                            self._analysis["node_types"][self._keep_synthetic_node(item)] = kind
                        later_bindings.append(binding)
                        later_super_arguments[names[position]] = identifier
                later_groups.append(
                    (
                        later_bindings,
                        [self._rename_parent_parameter(statement, later_renamed) for statement in owner_body],
                        owner_super is not None,
                    )
                )
                inlined_owners.add(owner_index)
                continue
            if constructor.type.effects - {"Blocking"} and (owner == class_symbol.mro[1] or performs):
                if owner != class_symbol.mro[1] or any(
                    child.type == ASTType.CALL_EXPRESSION and child.value == "super"
                    for child in constructor.declaration.children[1:]
                ):
                    return False
                has_receiver = bool(constructor.type.parameter_names and constructor.type.parameter_names[0] == "self")
                parameter_names = constructor.type.parameter_names[int(has_receiver) :]
                parameter_types = constructor.type.parameters[int(has_receiver) :]
                defaults = constructor.type.defaults[int(has_receiver) :]
                arguments = (
                    tuple(
                        pooled.get(parameter, default)
                        for parameter, default in zip(parameter_names, defaults, strict=True)
                    )
                    if pooled is not None
                    else explicit_super.metadata.get("bound_arguments", ())
                    if explicit_super is not None
                    else defaults
                )
                if len(arguments) != len(parameter_types):
                    return False
                source_indices = (
                    explicit_super.metadata.get("bound_argument_source_indices", ())
                    if explicit_super is not None and pooled is None
                    else ()
                )
                if (
                    explicit_super is not None
                    and pooled is None
                    and len(source_indices) != len(explicit_super.children)
                ):
                    return False
                omitted = (
                    explicit_super.metadata.get("bound_argument_defaults", ())
                    if explicit_super is not None and pooled is None
                    else (True,) * len(arguments)
                )
                order = [*source_indices, *(index for index in range(len(arguments)) if index not in source_indices)]
                for index in order:
                    name, parameter_type, argument = parameter_names[index], parameter_types[index], arguments[index]
                    if index < len(omitted) and omitted[index]:
                        # `defaults` has the type arguments of the base, and the bound default of the call has not.
                        argument = self._rename_parent_parameter(
                            defaults[index] if pooled is None else argument, renamed
                        )
                    if (
                        argument is None
                        or not self._cps_supported_operation_result(parameter_type)
                        or argument.type != ASTType.PERFORM_EXPRESSION
                        and not self._handle_computation_is_pure(argument)
                        and self._cps_effectful_call(argument) is None
                        and self._cps_normalized_operands(argument) is None
                    ):
                        return False
                    local_name = f".sigil.constructor.parent.{name}"
                    renamed[name] = local_name
                    binding = ASTNode(ASTType.VARIABLE_DECLARATION, ASTDeclaration(local_name, None), [argument])
                    self._synthetic_node_types[self._keep_synthetic_node(binding)] = parameter_type
                    self._analysis["node_types"][self._keep_synthetic_node(binding)] = parameter_type
                    parent_bindings.append(binding)
                parent_statements.extend(constructor.declaration.children)
            elif explicit_super is None and any(
                default is None
                for name, default in zip(constructor.type.parameter_names, constructor.type.defaults, strict=True)
                if name != "self"
            ):
                return False
        receiver_type = ClassType(layout_name)
        returned = ASTNode(ASTType.IDENTIFIER, "self", token=node.token)
        self._synthetic_node_types[self._keep_synthetic_node(returned)] = receiver_type
        self._analysis["node_types"][self._keep_synthetic_node(returned)] = receiver_type
        assignments = []
        for field_name, default in self._class_defaults.get(layout_name, {}).items():
            if (
                default.type != ASTType.PERFORM_EXPRESSION
                and not self._handle_computation_is_pure(default)
                and self._cps_normalized_operands(default) is None
            ):
                return False
            target = ASTNode(ASTType.CLASS_MEMBER_ACCESS, "self", [ASTNode(ASTType.IDENTIFIER, field_name)])
            field_type = self._class_field_types[layout_name][field_name]
            self._synthetic_node_types[self._keep_synthetic_node(target)] = field_type
            self._analysis["node_types"][self._keep_synthetic_node(target)] = field_type
            assignments.append(ASTNode(ASTType.ASSIGNMENT_EXPRESSION, children=[target, default]))
        statements = contract
        inlined_parent = bool(parent_statements)
        body = node.children[1:] if explicit_super is not None else node.children
        parent_super = None
        if (
            inlined_parent
            and parent_statements[0].type == ASTType.CALL_EXPRESSION
            and parent_statements[0].value == "super"
        ):
            parent_super = parent_statements.pop(0)
        if parent_super is not None and not parent_super_bindings and not staged_parent_arguments:
            names = parent_super.metadata.get("bound_argument_names", ())
            indices = parent_super.metadata.get("bound_argument_source_indices", ())
            if len(indices) != len(parent_super.children):
                return False
            for index, (supplied, position) in enumerate(zip(parent_super.children, indices, strict=True)):
                if position >= len(names):
                    return False
                argument = supplied.children[0] if supplied.type == ASTType.NAMED_ARGUMENT else supplied
                argument = self._rename_parent_parameter(argument, renamed)
                kind = self._node_semantic_type(argument)
                if kind is None or not self._cps_supported_operation_result(kind):
                    return False
                local_name = f".sigil.constructor.parent.super.{index}"
                identifier = ASTNode(ASTType.IDENTIFIER, local_name, token=argument.token)
                binding = ASTNode(ASTType.VARIABLE_DECLARATION, ASTDeclaration(local_name, None), [argument])
                for item in (identifier, binding):
                    self._synthetic_node_types[self._keep_synthetic_node(item)] = kind
                    self._analysis["node_types"][self._keep_synthetic_node(item)] = kind
                parent_super_bindings.append(binding)
                staged_parent_arguments[names[position]] = identifier
        if renamed:
            parent_statements = [self._rename_parent_parameter(statement, renamed) for statement in parent_statements]
        later_statements = []
        for bindings, owner_body, has_super in reversed(later_groups):
            later_statements = (
                [*bindings, *later_statements, *owner_body]
                if has_super
                else [*bindings, *owner_body, *later_statements]
            )
        insertion_marker = ASTNode(ASTType.NONE_LITERAL)
        if inlined_parent and parent_super is None:
            ordered = [
                *assignments,
                *pooled_bindings,
                *parent_bindings,
                *parent_statements,
                insertion_marker,
                *later_statements,
                *body,
            ]
        else:
            ordered = [
                *assignments,
                *pooled_bindings,
                *parent_bindings,
                *parent_super_bindings,
                insertion_marker,
                *later_statements,
                *parent_statements,
                *body,
            ]

        def stage_constructor_statement(statement, position):
            if statement.type == ASTType.MATCH_STATEMENT:
                arms = []
                for arm_index, arm in enumerate(statement.children):
                    if len(arm.children) not in {2, 3} or arm.children[-1].type != ASTType.ASSIGNMENT_EXPRESSION:
                        arms.append(arm)
                        continue
                    staged = stage_constructor_statement(arm.children[-1], f"{position}.arm.{arm_index}")
                    if staged is None:
                        return None
                    arms.append(
                        ASTNode(
                            arm.type,
                            arm.value,
                            [*arm.children[:-1], *staged],
                            arm.token,
                            {**arm.metadata, "cps_arm": True, "cps_guarded": len(arm.children) == 3},
                        )
                    )
                return [ASTNode(statement.type, statement.value, arms, statement.token, dict(statement.metadata))]
            if statement.type == ASTType.TRY_STATEMENT:
                nested = []
                for nested_index, child in enumerate(statement.value):
                    staged = stage_constructor_statement(child, f"{position}.{nested_index}")
                    if staged is None:
                        return None
                    nested.extend(staged)
                return [ASTNode(statement.type, nested, statement.children, statement.token, dict(statement.metadata))]
            if (
                statement.type == ASTType.ASSIGNMENT_EXPRESSION
                and statement.children[0].type == ASTType.CLASS_MEMBER_ACCESS
            ):
                original = statement.children[0]
                if original.value == "self":
                    target = ASTNode(
                        original.type, original.value, list(original.children), original.token, dict(original.metadata)
                    )
                    field_type = self._class_field_types[layout_name][str(target.children[0].value)]
                    self._synthetic_node_types[self._keep_synthetic_node(target)] = field_type
                    self._analysis["node_types"][self._keep_synthetic_node(target)] = field_type
                    statement = ASTNode(
                        statement.type, statement.value, [target, statement.children[1]], statement.token
                    )
            if (
                statement.type == ASTType.ASSIGNMENT_EXPRESSION
                and statement.children[1].type == ASTType.PERFORM_EXPRESSION
            ):
                target, performed = statement.children
                if target.type != ASTType.CLASS_MEMBER_ACCESS or target.value != "self":
                    return None
                result_type = self._node_semantic_type(performed)
                name = f".sigil.constructor.result.{position}"
                result = ASTNode(ASTType.IDENTIFIER, name, token=performed.token)
                binding = ASTNode(ASTType.VARIABLE_DECLARATION, ASTDeclaration(name, None), [performed])
                for item in (result, binding):
                    self._synthetic_node_types[self._keep_synthetic_node(item)] = result_type
                    self._analysis["node_types"][self._keep_synthetic_node(item)] = result_type
                return [binding, ASTNode(statement.type, statement.value, [target, result], statement.token)]
            return [statement]

        insertion_position = 0
        for index, statement in enumerate(ordered):
            if statement is insertion_marker:
                insertion_position = len(statements)
                continue
            staged = stage_constructor_statement(statement, str(index))
            if staged is None:
                return False
            statements.extend(staged)
        if class_symbol.bases and (
            inlined_parent
            and len(class_symbol.mro) > 2
            or not inlined_parent
            and (
                explicit_super is not None
                or any(
                    "new" in base.methods
                    for owner_index, owner in enumerate(class_symbol.mro[1:], start=1)
                    if owner_index not in inlined_owners
                    if (base := self._class_mro_symbol(class_symbol, owner)) is not None
                )
            )
        ):
            super_bindings = []
            staged_defaults = set()
            rewrite_defaults = set()
            if inlined_parent:
                inherited_defaults = []
                for owner_index, owner in enumerate(class_symbol.mro[2:], start=2):
                    if owner_index in inlined_owners:
                        continue
                    base = self._class_mro_symbol(class_symbol, owner)
                    constructor = base.methods.get("new") if base is not None else None
                    if constructor is None:
                        continue
                    parent_base = self._class_mro_symbol(class_symbol, class_symbol.mro[1])
                    target = parent_base.mro[1] if parent_base is not None and len(parent_base.mro) > 1 else None
                    supplied = (
                        dict(
                            zip(
                                parent_super.metadata.get("bound_argument_names", ()),
                                parent_super.metadata.get("bound_arguments", ()),
                                strict=True,
                            )
                        )
                        if parent_super is not None and owner == target
                        else {}
                    )
                    has_receiver = bool(
                        constructor.type.parameter_names and constructor.type.parameter_names[0] == "self"
                    )
                    for index, (parameter, default) in enumerate(
                        zip(
                            constructor.type.parameter_names[int(has_receiver) :],
                            constructor.type.defaults[int(has_receiver) :],
                            strict=True,
                        )
                    ):
                        argument = (
                            staged_parent_arguments[parameter]
                            if owner == target and parameter in staged_parent_arguments
                            else pooled[parameter]
                            if pooled is not None and parameter in pooled
                            else supplied.get(parameter, default)
                        )
                        if argument is not None and renamed:
                            argument = self._rename_parent_parameter(argument, renamed)
                        inherited_defaults.append(((owner, parameter), argument))
                if any(default is None for _, default in inherited_defaults):
                    return False
                names = [key for key, _ in inherited_defaults]
                bound = [default for _, default in inherited_defaults]
            else:
                bound = (
                    list(explicit_super.metadata.get("bound_arguments", ()))
                    if explicit_super is not None
                    else list(parent_constructor.type.defaults)
                    if parent_constructor is not None
                    else []
                )
                names = (
                    explicit_super.metadata.get("bound_argument_names", ())
                    if explicit_super is not None
                    else parent_constructor.type.parameter_names
                    if parent_constructor is not None
                    else ()
                )
                if pooled is not None:
                    bound = [pooled.get(name, argument) for name, argument in zip(names, bound, strict=False)]
                    names = list(names)
                    first_owner = class_symbol.mro[1]
                    first_base = self._class_mro_symbol(class_symbol, first_owner)
                    first_constructor = first_base.methods.get("new") if first_base is not None else None
                    if first_constructor is not None:
                        defaults = [
                            (parameter, default)
                            for parameter, default in zip(
                                first_constructor.type.parameter_names, first_constructor.type.defaults, strict=True
                            )
                            if parameter != "self" and parameter not in pooled and default is not None
                        ]
                        if any(not self._cps_cleanup_expression_is_synchronous(default) for _, default in defaults):
                            for parameter, default in defaults:
                                staged_defaults.add(len(bound))
                                rewrite_defaults.add(len(bound))
                                names.append((first_owner, parameter))
                                bound.append(default)
            staging_order = list(range(len(bound)))
            if (
                pooled is None
                and not inlined_parent
                and (
                    explicit_super is not None
                    or any(not self._cps_cleanup_expression_is_synchronous(argument) for argument in bound)
                )
            ):
                source_indices = (
                    explicit_super.metadata.get("bound_argument_source_indices", ())
                    if explicit_super is not None
                    else ()
                )
                if explicit_super is not None and len(source_indices) != len(explicit_super.children):
                    return False
                staging_order = [*source_indices, *(index for index in staging_order if index not in source_indices)]
                staged_defaults.update(staging_order)
                rewrite_defaults.update(
                    index
                    for index, omitted in enumerate(
                        explicit_super.metadata.get("bound_argument_defaults", ())
                        if explicit_super is not None
                        else (True,) * len(bound)
                    )
                    if omitted
                )
            default_renamed = {
                name: value.value
                for name, value in (pooled or {}).items()
                if isinstance(name, str) and value.type == ASTType.IDENTIFIER
            }
            for index in staging_order:
                argument = bound[index]
                if index in rewrite_defaults and default_renamed:
                    argument = self._rename_parent_parameter(argument, default_renamed)
                pure = self._cps_cleanup_expression_is_synchronous(argument)
                if pure and index not in staged_defaults:
                    continue
                if (
                    not pure
                    and argument.type != ASTType.PERFORM_EXPRESSION
                    and self._cps_effectful_call(argument) is None
                    and self._cps_normalized_operands(argument) is None
                ):
                    return False
                result_type = self._node_semantic_type(argument)
                name = f".sigil.constructor.super.{index}"
                result = ASTNode(ASTType.IDENTIFIER, name, token=argument.token)
                binding = ASTNode(ASTType.VARIABLE_DECLARATION, ASTDeclaration(name, None), [argument])
                for item in (result, binding):
                    self._synthetic_node_types[self._keep_synthetic_node(item)] = result_type
                    self._analysis["node_types"][self._keep_synthetic_node(item)] = result_type
                super_bindings.append(binding)
                bound[index] = result
                if index in staged_defaults:
                    parameter = names[index]
                    default_renamed[parameter[1] if isinstance(parameter, tuple) else parameter] = name
            inherited = ASTNode(
                ASTType.CALL_EXPRESSION,
                "super",
                children=bound,
                metadata={
                    **(explicit_super.metadata if explicit_super is not None else {}),
                    "specialized_signature": FunctionType("fn", (), NONE),
                    "bound_arguments": bound,
                    "bound_argument_names": names,
                    "bound_argument_defaults": [False] * len(names),
                },
            )
            self._synthetic_node_types[self._keep_synthetic_node(inherited)] = NONE
            self._analysis["node_types"][self._keep_synthetic_node(inherited)] = NONE
            statements[insertion_position:insertion_position] = [*super_bindings, inherited]
        self._constructor_executed = ({0, 1} if inlined_parent else {0}) | inlined_owners
        self._constructor_initialized_fields = set(self._class_defaults.get(layout_name, {}))
        statements.append(ASTNode(ASTType.RETURN_STATEMENT, children=[returned]))
        has_receiver = bool(declaration.params and declaration.params[0].name == "self")
        parameters = [ASTTypeValue("self", None), *declaration.params[int(has_receiver) :]]
        source = ASTNode(
            ASTType.FUNCTION_DECLARATION,
            replace(declaration, params=parameters),
            statements,
            node.token,
            {"cps_constructor": True},
        )
        specialized = replace(
            signature,
            returns=receiver_type,
            parameters=(receiver_type, *signature.parameters[int(has_receiver) :]),
            parameter_names=("self", *signature.parameter_names[int(has_receiver) :]),
            defaults=(None, *signature.defaults[int(has_receiver) :]),
            default_effects=(frozenset(), *signature.default_effects[int(has_receiver) :]),
        )
        return self._emit_normalized_cps_entry(
            source, function, specialized, argument_offset=0
        ) or self._emit_sequence_cps_entry(source, function, specialized, argument_offset=0)
