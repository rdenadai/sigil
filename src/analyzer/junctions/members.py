"""Junction member access and method calls."""

from __future__ import annotations

from collections.abc import Callable
from copy import deepcopy
from typing import Any

from src.analyzer.expressions.builtin_members import builtin_methods, changes_receiver, has_builtin_methods
from src.analyzer.iterables import as_list
from src.analyzer.schema import TypeMismatchError
from src.analyzer.symbols import ClassSymbol, ModuleSymbol, RecordSymbol, RefinementSymbol, VariableSymbol
from src.analyzer.types import (
    ClassType,
    EntryType,
    GenericType,
    JunctionType,
    ProtocolType,
    RecordType,
    SemanticType,
    TypeParameterType,
    takes_junction,
    UnknownType,
)
from src.parser.schema import ASTNode, ASTType


class JunctionMemberAnalyzerMixin:
    def _visit_ClassMemberAccess(self: Any, node: ASTNode) -> ASTNode:
        self._apply_class_argument(node)
        receiver_expression = node.metadata.get("junction_receiver_expression")
        if receiver_expression is not None:
            # The type that the member must have says nothing about its receiver.
            if not node.metadata.pop("visited_receiver", False):
                receiver_expression = self._visit_expecting(receiver_expression, None)
            receiver_type = self._node_type(receiver_expression)
            node.metadata["junction_receiver_type"] = receiver_type
            receiver = None
            if not isinstance(receiver_type, JunctionType):
                node.metadata["receiver_type"] = receiver_type
                node.metadata["scalar_temporary_receiver"] = True
        else:
            receiver = self.current_scope.lookup(str(node.value))
            receiver_type = node.metadata.get("receiver_type")
            if receiver_type is None and receiver is not None:
                receiver_type = receiver.type
        if not isinstance(receiver_type, JunctionType):
            return self._visit_scalar_receiver_member(node, receiver, receiver_type, receiver_expression)
        if isinstance(receiver, VariableSymbol):
            node.metadata["junction_receiver_symbol"] = receiver

        member = node.children[0] if node.children else None
        nested_member = self._innermost_member(member)
        if member is not None and member.type != ASTType.CALL_EXPRESSION and nested_member is not None:
            if nested_member.type == ASTType.CALL_EXPRESSION:
                return self._hoist_junction_receiver(node, nested_member)

        plan, result_type = self._analyze_junction_member_access(node, receiver_type)
        if member is not None and member.type == ASTType.CALL_EXPRESSION and plan[0] == "junction":
            for call in self._junction_leaf_calls(plan):
                self._check_member_call(member, call.metadata.get("callee_effects", ()), self._node_type(call))
        if (
            node.children
            and node.children[0].type == ASTType.CALL_EXPRESSION
            and plan[0] == "junction"
            and any(child_plan[0] == "junction" for child_plan in plan[2])
        ):
            return self._visit_nested_junction_methods(node, plan, result_type, receiver_type)
        self._check_junction_member_plan(node, member, plan)
        if node.children and node.children[0].type == ASTType.CALL_EXPRESSION and plan[0] == "junction":
            self._check_junction_method_calls(node, plan)
            result_type = self._junction_method_result(node, plan, receiver_type)
        node.metadata["junction_member_plan"] = plan
        self._record_type(node, result_type)
        if node.children and node.children[0].type == ASTType.CALL_EXPRESSION:
            self._record_junction_member_call(node.children[0], plan, result_type)
        return node

    @staticmethod
    def _innermost_member(member: ASTNode | None) -> ASTNode | None:
        nested_member = member
        while (
            nested_member is not None and nested_member.type == ASTType.CLASS_MEMBER_ACCESS and nested_member.children
        ):
            nested_member = nested_member.children[0]
        return nested_member

    @staticmethod
    def _calls_through_module(receiver: object, member: ASTNode | None) -> bool:
        """Whether only modules and a type stand before the call, as in `doors.Door.open(1)`."""
        if not isinstance(receiver, ModuleSymbol):
            return False
        symbol: object = receiver
        while member is not None and member.type == ASTType.CLASS_MEMBER_ACCESS and isinstance(symbol, ModuleSymbol):
            symbol = symbol.members.get(str(member.value))
            member = member.children[0] if member.children else None
        return (
            member is not None
            and member.type == ASTType.CALL_EXPRESSION
            and isinstance(symbol, (ModuleSymbol, ClassSymbol, RecordSymbol, RefinementSymbol))
        )

    def _calls_field_of_junction(self: Any, node: ASTNode) -> bool:
        """Whether a chain ends in a call on a field of a junction that is itself a field, as `a.each.b.run()` does."""
        types = self._field_chain_types(node)
        if not isinstance(types[-1], JunctionType) and (len(types) < 2 or not isinstance(types[-2], JunctionType)):
            return False
        # A junction ends the known part of the chain, so its own field and the call must follow it.
        position = next(index for index, kind in enumerate(types) if isinstance(kind, JunctionType))
        member = node
        for _ in range(position + 1):
            member = member.children[0]
        return member.type != ASTType.CALL_EXPRESSION

    def _hoist_junction_receiver(self: Any, node: ASTNode, nested_member: ASTNode) -> ASTNode:
        """Analyze the field chain before a trailing call as a temporary receiver of that call."""
        receiver_node = deepcopy(node)
        field = receiver_node
        while field.children and field.children[0].type == ASTType.CLASS_MEMBER_ACCESS:
            field = field.children[0]
        field.children = []
        index = getattr(self, "_junction_receiver_count", 0)
        self._junction_receiver_count = index + 1
        node.value = f"__junction_receiver_{index}"
        node.children = [nested_member]
        node.metadata["junction_receiver_expression"] = receiver_node
        return self._visit_ClassMemberAccess(node)

    def _visit_scalar_receiver_member(
        self: Any,
        node: ASTNode,
        receiver: object,
        receiver_type: SemanticType | None,
        receiver_expression: ASTNode | None,
    ) -> ASTNode:
        member = node.children[0] if node.children else None
        nested_member = self._innermost_member(member)
        if (
            receiver_expression is None
            and member is not nested_member
            and nested_member is not None
            and nested_member.type == ASTType.CALL_EXPRESSION
            and not self._calls_through_module(receiver, member)
            and (self._is_junction_expression(nested_member) or self._calls_field_of_junction(node))
        ):
            return self._hoist_junction_receiver(node, nested_member)
        on_super = node.value == "super" and receiver is None and receiver_expression is None
        if on_super and (own := self.current_scope.lookup("self")) is not None:
            receiver_type = own.type
        class_type = receiver_type.base if isinstance(receiver_type, GenericType) else receiver_type
        builtin = builtin_methods(as_list(receiver_type)) if receiver_type is not None else None
        scalar_instance_method = (
            (
                isinstance(receiver, VariableSymbol)
                or node.value == "$safe_receiver"
                or receiver_expression is not None
                or on_super
            )
            and member is not None
            and member.type == ASTType.CALL_EXPRESSION
            and (
                isinstance(class_type, (ClassType, ProtocolType, TypeParameterType))
                # A method that changes a collection would run once for each member.
                or receiver_type is not None
                and builtin is not None
                and member.value in builtin[1]
                and not changes_receiver(receiver_type, member.value)
            )
        )
        if not scalar_instance_method or self._names_type_parameter(node, receiver):
            return super()._visit_ClassMemberAccess(node)  # type: ignore[misc]
        assert member is not None
        previous_binding = getattr(self, "_junction_call_binding", False)
        self._junction_call_binding = True
        try:
            visited = super()._visit_ClassMemberAccess(node)  # type: ignore[misc]
        finally:
            self._junction_call_binding = previous_binding
        if "bound_argument_source_indices" not in member.metadata:
            return visited
        return self._distribute_scalar_receiver_call(node, member, visited, receiver_type)

    def _visit_static_requirement(self: Any, node: ASTNode) -> ASTNode:
        visit = super()._visit_static_requirement  # type: ignore[misc]
        return self._visit_static_call(node, node.children[0], lambda: visit(node))

    def _visit_static_value(self: Any, node: ASTNode, member: ASTNode, kind: SemanticType) -> ASTNode:
        visit = super()._visit_static_value  # type: ignore[misc]
        return self._visit_static_call(node, member, lambda: visit(node, member, kind))

    def _visit_protocol_record_or_class_member(
        self: Any, node: ASTNode, receiver: object, receiver_type: SemanticType
    ) -> ASTNode:
        visit = super()._visit_protocol_record_or_class_member  # type: ignore[misc]
        member = node.children[0] if node.children else None
        if isinstance(receiver, ClassSymbol) and member is not None and member.type == ASTType.CALL_EXPRESSION:
            method = self._find_method(receiver, str(member.value))
            if method is not None and method.is_static:
                return self._visit_static_call(node, member, lambda: visit(node, receiver, receiver_type))
        return visit(node, receiver, receiver_type)

    def _visit_static_call(self: Any, node: ASTNode, member: ASTNode, visit: Callable[[], ASTNode]) -> ASTNode:
        """Analyze a call of a static method, which runs for each member of a junction as a function does."""
        previous_binding = getattr(self, "_junction_call_binding", False)
        self._junction_call_binding = True
        try:
            visited = visit()
        finally:
            self._junction_call_binding = previous_binding
        self._distribute_call_arguments(member, member)
        if member.metadata.get("junction_distributed_arguments"):
            member.metadata["junction_static_call"] = True
            self._record_type(node, self._value_type(member))
        return visited

    def _distribute_scalar_receiver_call(
        self: Any, node: ASTNode, member: ASTNode, visited: ASTNode, receiver_type: SemanticType
    ) -> ASTNode:
        bound_types = member.metadata.get("bound_argument_types", ())
        bound_arguments = member.metadata.get("bound_arguments", ())
        source_indices = member.metadata.get("bound_argument_source_indices", ())
        distributed = self._distributed_method_arguments(member, source_indices, bound_types)
        if not distributed:
            return visited
        self._check_member_call(member, member.metadata.get("callee_effects", ()), self._node_type(member))
        names = member.metadata.get("bound_argument_names", ())
        defaults = member.metadata.get("bound_argument_defaults", ())
        if any(
            is_default and self._junction_default_references(bound_arguments[index], names)
            for index, is_default in enumerate(defaults)
        ):
            self._raise_error(
                "Distributed method calls cannot use parameter-dependent defaults",
                node,
                TypeMismatchError,
                code="E0382",
            )
        if any(
            is_default and self._junction_default_references(bound_arguments[index], names, include_receiver=True)
            for index, is_default in enumerate(defaults)
        ):
            self._raise_error(
                "Distributed method calls cannot use receiver-dependent defaults", node, TypeMismatchError, code="E0382"
            )
        combinations = [()]
        for _, junction_type in distributed:
            combinations = [(*combo, member) for combo in combinations for member in junction_type.members]  # type: ignore[misc]
        mode = distributed[0][1].mode
        result_type = JunctionType(
            mode,
            tuple(self._junction_nested_call_result(members, self._value_type(member)) for members in combinations),
        )
        member.metadata["junction_distributed_arguments"] = tuple(index for index, _ in distributed)
        member.metadata["junction_argument_modes"] = tuple(
            (index, junction_type.mode) for index, junction_type in distributed
        )
        member.metadata["junction_result_mode"] = mode
        node.metadata["junction_scalar_receiver_distributed"] = True
        node.metadata["junction_scalar_receiver_type"] = as_list(receiver_type)
        self._record_type(member, result_type)
        self._record_type(visited, result_type)
        return visited

    def _distributed_method_arguments(
        self: Any, call: ASTNode, source_indices: tuple[int, ...], parameter_types: tuple[SemanticType, ...]
    ) -> list[tuple[int, JunctionType]]:
        """Return the junction arguments a method call distributes over, by parameter index."""
        distributed = []
        source_arguments = [
            argument
            for child in call.children
            for argument in (child.metadata["spread_items"] if child.type == ASTType.SPREAD_EXPRESSION else [child])
        ]
        for source_index, source_argument in enumerate(source_arguments):
            argument = (
                source_argument.children[0] if source_argument.type == ASTType.NAMED_ARGUMENT else source_argument
            )
            argument_type = self._node_type(argument)
            parameter_index = source_indices[source_index]
            parameter_type = parameter_types[parameter_index]
            if isinstance(argument_type, JunctionType) and not takes_junction(parameter_type):
                distributed.append((parameter_index, argument_type))
        return distributed

    def _visit_nested_junction_methods(
        self: Any, node: ASTNode, plan: tuple, result_type: JunctionType, receiver_type: JunctionType
    ) -> ASTNode:
        calls = self._junction_leaf_calls(plan)
        first_omitted = self._bind_nested_junction_calls(node, calls)
        first_call = calls[0]
        member_call = node.children[0]
        if any(argument.metadata.get("invalid_spread") for argument in first_call.children):
            # The number of arguments is unknown, and the spread is already reported.
            self._error_nodes.add(id(node))
            self._record_type(node, UnknownType())
            return node
        member_call.metadata.update(first_call.metadata)
        if first_omitted or any(arg.type == ASTType.NAMED_ARGUMENT for arg in member_call.children):
            member_call.metadata["junction_named_binding"] = True
        specializations = self._junction_method_specializations(member_call, calls)
        if specializations:
            member_call.metadata["junction_member_method_specializations"] = tuple(specializations)
        for source_argument, analyzed_argument in zip(member_call.children, first_call.children, strict=True):
            self._copy_analyzed_node(source_argument, analyzed_argument)
        distributed = self._distributed_method_arguments(
            member_call,
            first_call.metadata.get("bound_argument_source_indices", ()),
            first_call.metadata.get("bound_argument_types", ()),
        )
        if distributed:
            combinations = 1
            for _, argument_type in distributed:
                combinations *= len(argument_type.members)
            result_type = JunctionType(
                receiver_type.mode,
                tuple(member for member in result_type.members for _ in range(combinations)),
            )
            member_call.metadata["junction_distributed_arguments"] = tuple(index for index, _ in distributed)
        node.metadata["junction_member_plan"] = plan
        self._record_type(member_call, result_type)
        return self._record_type(node, result_type) and node

    @classmethod
    def _junction_leaf_calls(cls, branch: tuple) -> list[ASTNode]:
        if branch[0] == "member":
            return [branch[2].children[0]]
        return [call for child in branch[2] for call in cls._junction_leaf_calls(child)]

    def _bind_nested_junction_calls(self: Any, node: ASTNode, calls: list[ASTNode]) -> list[int]:
        """Check that nested junction methods agree and order each call's arguments; return omitted indices."""
        signatures = [tuple(call.metadata.get("bound_argument_types", ())) for call in calls]
        if any(signature != signatures[0] for signature in signatures[1:]):
            self._raise_error("Junction methods require compatible signatures", node, TypeMismatchError, code="E0382")
        first_call = calls[0]
        first_names = first_call.metadata.get("bound_argument_names", ())
        first_indices = first_call.metadata.get("bound_argument_source_indices", ())
        first_omitted = [index for index in range(len(first_names)) if index not in first_indices]

        nested_defaults = []
        for call in calls:
            arguments = call.metadata.get("bound_arguments", ())
            names = call.metadata.get("bound_argument_names", ())
            omitted_defaults = tuple(
                sorted(
                    (names[index], self._junction_default_shape(argument))
                    for index, (argument, is_default) in enumerate(
                        zip(arguments, call.metadata.get("bound_argument_defaults", ()), strict=True)
                    )
                    if is_default
                )
            )
            if any(
                is_default and self._junction_default_references(argument, names, include_receiver=True)
                for argument, is_default in zip(
                    arguments, call.metadata.get("bound_argument_defaults", ()), strict=True
                )
            ):
                self._raise_error(
                    "Nested junction methods cannot use dependent defaults", node, TypeMismatchError, code="E0382"
                )
            if (first_omitted or any(arg.type == ASTType.NAMED_ARGUMENT for arg in node.children[0].children)) and any(
                name not in names for name in first_names
            ):
                self._raise_error(
                    "Junction methods require compatible parameter names", node, TypeMismatchError, code="E0382"
                )
            member_indices = call.metadata.get("bound_argument_source_indices", ())
            argument_order = [0, *(index + 1 for index in member_indices)]
            argument_order.extend(names.index(first_names[index]) + 1 for index in first_omitted)
            call.metadata["junction_method_argument_order"] = tuple(argument_order)
            nested_defaults.append(omitted_defaults)
        if any(default != nested_defaults[0] for default in nested_defaults[1:]):
            self._raise_error(
                "Junction methods require identical defaults for omitted arguments",
                node,
                TypeMismatchError,
                code="E0382",
            )
        return first_omitted

    @staticmethod
    def _junction_method_specializations(member_call: ASTNode, calls: list[ASTNode]) -> list[tuple]:
        specializations = []
        for call in calls:
            type_arguments = tuple(call.metadata.get("resolved_type_arguments", ()))
            if type_arguments:
                specializations.append(
                    (
                        call.metadata.get("receiver_class"),
                        str(member_call.value),
                        type_arguments,
                        call.metadata.get("resolved_method_owner"),
                        call.metadata.get("virtual_slot_root"),
                    )
                )
        return specializations

    def _check_junction_member_plan(self: Any, node: ASTNode, member: ASTNode | None, plan: tuple) -> None:
        for member_plan in plan[2] if plan[0] == "junction" else ():
            if member_plan[0] == "junction":
                continue
            member_type = member_plan[1]
            class_type = member_type.base if isinstance(member_type, GenericType) else member_type
            if not isinstance(class_type, (ClassType, RecordType, ProtocolType, EntryType, JunctionType)):
                if member is not None and member.type == ASTType.CALL_EXPRESSION and has_builtin_methods(class_type):
                    continue
                self._raise_error(
                    f"Junction member access is not supported for '{member_type}'",
                    node,
                    TypeMismatchError,
                    code="E0382",
                )

    def _check_junction_method_calls(self: Any, node: ASTNode, plan: tuple) -> None:
        """Check that junction member methods agree and order each call's arguments."""
        signatures = [
            tuple(member_plan[2].children[0].metadata.get("bound_argument_types", ())) for member_plan in plan[2]
        ]
        if signatures and any(signature != signatures[0] for signature in signatures[1:]):
            self._raise_error("Junction methods require compatible signatures", node, TypeMismatchError, code="E0382")
        defaults = []
        first_call = plan[2][0][2].children[0]
        source_indices = first_call.metadata.get("bound_argument_source_indices", ())
        first_names = first_call.metadata.get("bound_argument_names", ())
        first_omitted = [index for index in range(len(first_names)) if index not in source_indices]
        for member_plan in plan[2]:
            analyzed_call = member_plan[2].children[0]
            bound_arguments = analyzed_call.metadata.get("bound_arguments", ())
            member_indices = analyzed_call.metadata.get("bound_argument_source_indices", ())
            supplied = set(member_indices)
            names = analyzed_call.metadata.get("bound_argument_names", ())
            omitted = [argument for index, argument in enumerate(bound_arguments) if index not in supplied]
            if any(self._uses_receiver(argument) for argument in omitted):
                self._raise_error(
                    "Junction methods cannot use receiver-dependent defaults", node, TypeMismatchError, code="E0382"
                )
            if any(self._junction_default_references(argument, names) for argument in omitted):
                self._raise_error(
                    "Junction methods cannot use parameter-dependent defaults", node, TypeMismatchError, code="E0382"
                )
            defaults.append(
                tuple(
                    sorted(
                        (names[index], self._junction_default_shape(argument))
                        for index, argument in enumerate(bound_arguments)
                        if index not in supplied
                    )
                )
            )
            if any(first_names[index] not in names for index in first_omitted):
                self._raise_error(
                    "Junction methods require compatible parameter names", node, TypeMismatchError, code="E0382"
                )
            argument_order = [0, *(index + 1 for index in member_indices)]
            argument_order.extend(names.index(first_names[index]) + 1 for index in first_omitted)
            analyzed_call.metadata["junction_method_argument_order"] = tuple(argument_order)
        if defaults and any(default != defaults[0] for default in defaults[1:]):
            self._raise_error(
                "Junction methods require identical defaults for omitted arguments",
                node,
                TypeMismatchError,
                code="E0382",
            )

    @classmethod
    def _uses_receiver(cls, argument: ASTNode) -> bool:
        return (argument.type in {ASTType.IDENTIFIER, ASTType.CLASS_MEMBER_ACCESS} and argument.value == "self") or any(
            cls._uses_receiver(child) for child in argument.children
        )

    def _junction_method_result(self: Any, node: ASTNode, plan: tuple, receiver_type: JunctionType) -> JunctionType:
        """Type a junction method call, distributing junction arguments; record the call metadata."""
        analyzed_calls = [member_plan[2].children[0] for member_plan in plan[2]]
        method_specializations = self._junction_method_specializations(node.children[0], analyzed_calls)
        result_members = []  # type: ignore[var-annotated]
        distributed_indices = set()
        for member_plan, analyzed_call in zip(plan[2], analyzed_calls, strict=True):
            result = self._value_type(member_plan[2])
            combinations = [()]
            call_distributed_indices = []
            for index, (argument, parameter_type) in enumerate(
                zip(
                    analyzed_call.metadata.get("bound_arguments", ()),
                    analyzed_call.metadata.get("bound_argument_types", ()),
                    strict=True,
                )
            ):
                argument_type = self._node_type(argument)
                if isinstance(argument_type, JunctionType) and not takes_junction(parameter_type):
                    members = argument_type.members if argument_type.mode == receiver_type.mode else (argument_type,)
                    combinations = [(*combo, member) for combo in combinations for member in members]  # type: ignore[misc]
                    distributed_indices.add(index)
                    call_distributed_indices.append(index)
            if call_distributed_indices:
                analyzed_call.metadata["junction_distributed_arguments"] = tuple(call_distributed_indices)
            result_members.extend(self._junction_nested_call_result(members, result) for members in combinations)
        result_type = JunctionType(receiver_type.mode, tuple(result_members))
        if method_specializations:
            node.children[0].metadata["junction_member_method_specializations"] = tuple(method_specializations)
        if distributed_indices:
            node.children[0].metadata["junction_distributed_arguments"] = tuple(sorted(distributed_indices))
        return result_type

    def _record_junction_member_call(self: Any, member_call: ASTNode, plan: tuple, result_type: SemanticType) -> None:
        self._record_type(member_call, result_type)
        first_plan = plan[2][0] if plan[0] == "junction" and plan[2] else None
        if first_plan is not None and first_plan[0] == "member":
            analyzed_call = first_plan[2].children[0]
            member_call.metadata.update(analyzed_call.metadata)
            for source_argument, analyzed_argument in zip(member_call.children, analyzed_call.children, strict=True):
                self._copy_analyzed_node(source_argument, analyzed_argument)
            self._bind_source_arguments(member_call, analyzed_call)

    def _copy_analyzed_node(self: Any, node: ASTNode, analyzed: ASTNode) -> None:
        node.metadata.update(analyzed.metadata)
        if node.type != analyzed.type:  # `'.'` for a `char` was read as `c'.'`, and `Color.Red` as a record.
            node.type, node.value, node.children = analyzed.type, analyzed.value, analyzed.children
        if id(analyzed) in self.node_types:  # The name of an argument, and its other syntax, has no type.
            self._record_type(node, self._value_type(analyzed))
        for child, analyzed_child in zip(node.children, analyzed.children, strict=False):
            self._copy_analyzed_node(child, analyzed_child)
        if isinstance(node.value, ASTNode) and isinstance(analyzed.value, ASTNode):
            self._copy_analyzed_node(node.value, analyzed.value)  # The subject of a `match`.
        self._bind_source_arguments(node, analyzed)

    def _bind_source_arguments(self: Any, node: ASTNode, analyzed: ASTNode) -> None:
        """Make a call name its own arguments, not the ones of the copy that the analysis visited."""
        if "bound_arguments" not in analyzed.metadata:
            return
        sources = {}
        for child, analyzed_child in zip(node.children, analyzed.children, strict=False):
            if child.type == analyzed_child.type == ASTType.NAMED_ARGUMENT:
                child, analyzed_child = child.children[0], analyzed_child.children[0]
            sources[id(analyzed_child)] = child
        node.metadata["bound_arguments"] = type(analyzed.metadata["bound_arguments"])(
            sources.get(id(argument), argument) for argument in analyzed.metadata["bound_arguments"]
        )

    def _analyze_junction_member_access(self: Any, node: ASTNode, receiver_type: SemanticType):
        receiver_type = receiver_type.wide or receiver_type
        if isinstance(receiver_type, JunctionType):
            plans = []
            result_types = []
            for member_type in receiver_type.members:
                plan, result_type = self._analyze_junction_member_access(node, member_type)
                plans.append(plan)
                result_types.append(result_type)
            return ("junction", receiver_type.mode, tuple(plans)), JunctionType(receiver_type.mode, tuple(result_types))

        if node.children and node.children[0].type == ASTType.CALL_EXPRESSION:
            method = str(node.children[0].value)
            if has_builtin_methods(receiver_type) and changes_receiver(receiver_type, method):
                self._raise_error(
                    "Cannot mutate frozen collection members of a junction", node, TypeMismatchError, code="E0366"
                )
        member_node = deepcopy(node)
        member_node.metadata["receiver_type"] = receiver_type
        previous_binding = getattr(self, "_junction_call_binding", False)
        self._junction_call_binding = True
        try:
            visited = super()._visit_ClassMemberAccess(member_node)  # type: ignore[misc]
        finally:
            self._junction_call_binding = previous_binding
        return ("member", receiver_type, visited), self._value_type(visited)
