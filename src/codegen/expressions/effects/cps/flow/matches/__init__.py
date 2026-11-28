"""CPS match arms for effectful results selected by a pure subject."""

from llvmlite import ir

from src.analyzer.types import BOOL
from src.parser.schema import ASTDeclaration, ASTNode, ASTType


class MatchCPSCodegenMixin:
    def _cps_effectful_match_guard(self, node, guard):
        return (
            (
                node.value.type in {ASTType.IDENTIFIER, ASTType.PERFORM_EXPRESSION}
                or self._handle_computation_is_pure(node.value)
            )
            and guard.type == ASTType.PERFORM_EXPRESSION
            and self._node_semantic_type(guard) == BOOL
            and all(self._handle_computation_is_pure(argument) for argument in guard.children)
        )

    def _emit_cps_guarded_match_arm(self, node, index, function, cleanup, parent_frame):
        arm = node.children[index]
        guard = arm.children[1]
        name = f".sigil.effect.match.guard.{len(self.module.globals)}"
        identifier = ASTNode(ASTType.IDENTIFIER, name, token=guard.token)
        binding = ASTNode(ASTType.VARIABLE_DECLARATION, ASTDeclaration(name, "bool"), [guard], guard.token)
        remaining = ASTNode(ASTType.MATCH_EXPRESSION, node.value, node.children[index + 1 :], node.token)
        self._synthetic_node_types[id(identifier)] = BOOL
        self._synthetic_node_types[id(binding)] = BOOL
        self._synthetic_node_types[id(remaining)] = self._node_semantic_type(node)
        self._analysis["node_types"][id(remaining)] = self._node_semantic_type(node)
        chosen = ASTNode(ASTType.RETURN_STATEMENT, children=[arm.children[-1]], token=arm.token)
        fallback = ASTNode(ASTType.RETURN_STATEMENT, children=[remaining], token=arm.token)
        conditional = ASTNode(
            ASTType.CONDITIONAL_STATEMENT,
            children=[
                ASTNode(ASTType.IF_STATEMENT, identifier, [chosen], arm.token),
                ASTNode(ASTType.ELSE_STATEMENT, children=[fallback]),
            ],
        )
        self._emit_cps_sequence([binding, conditional], function, cleanup=cleanup, parent_frame=parent_frame)

    def _emit_cps_guarded_match_statement_arm(
        self, node, index, suffix, function, on_fallthrough, cleanup, parent_frame, on_break, on_continue=None
    ):
        arm = node.children[index]
        guard = arm.children[1]
        name = f".sigil.effect.match.guard.{len(self.module.globals)}"
        identifier = ASTNode(ASTType.IDENTIFIER, name, token=guard.token)
        binding = ASTNode(ASTType.VARIABLE_DECLARATION, ASTDeclaration(name, "bool"), [guard], guard.token)
        remaining = ASTNode(ASTType.MATCH_STATEMENT, node.value, node.children[index + 1 :], node.token)
        self._synthetic_node_types[id(identifier)] = BOOL
        self._synthetic_node_types[id(binding)] = BOOL
        body = arm.children[2:] if arm.metadata.get("cps_guarded") else [arm.children[-1]]
        chosen = ASTNode(ASTType.IF_STATEMENT, identifier, [*body, *suffix], arm.token)
        fallback = ASTNode(ASTType.ELSE_STATEMENT, children=[remaining, *suffix])
        conditional = ASTNode(ASTType.CONDITIONAL_STATEMENT, children=[chosen, fallback])
        self._emit_cps_sequence(
            [binding, conditional],
            function,
            on_fallthrough,
            cleanup=cleanup,
            parent_frame=parent_frame,
            on_break=on_break,
            on_continue=on_continue,
        )

    def _cps_match_statement_supported(
        self, node, suffix, names, result_type, allow_fallthrough, allow_break, types=None
    ):
        subject_type = self._node_semantic_type(node.value)
        if (
            not self._cps_supported_operation_result(subject_type)
            or not self._handle_computation_is_pure(node.value)
            or not node.children
        ):
            return False
        for arm in node.children:
            pattern = arm.children[0]
            if not self._handle_computation_is_pure(pattern):
                return False
            if arm.metadata.get("cps_arm"):
                guarded = arm.metadata.get("cps_guarded")
                if guarded and not (
                    self._handle_computation_is_pure(arm.children[1])
                    or self._cps_effectful_match_guard(node, arm.children[1])
                ):
                    return False
                branch = arm.children[2:] if guarded else arm.children[1:]
                if not self._cps_sequence_supported(
                    [*branch, *suffix],
                    names | set(self._pattern_binding_names(pattern)),
                    result_type=result_type,
                    allow_fallthrough=allow_fallthrough,
                    allow_break=allow_break,
                    types=(types or {}).copy(),
                ):
                    return False
                continue
            if len(arm.children) == 3 and not (
                self._handle_computation_is_pure(arm.children[1])
                or self._cps_effectful_match_guard(node, arm.children[1])
            ):
                return False
            result = arm.children[-1]
            branch_names = names | set(self._pattern_binding_names(pattern))
            statements = (
                [result, *suffix] if result.type in {ASTType.PERFORM_EXPRESSION, ASTType.CALL_EXPRESSION} else suffix
            )
            if result.type not in {
                ASTType.PERFORM_EXPRESSION,
                ASTType.CALL_EXPRESSION,
            } and not self._handle_computation_is_pure(result):
                return False
            if not self._cps_sequence_supported(
                statements,
                branch_names,
                result_type=result_type,
                allow_fallthrough=allow_fallthrough,
                allow_break=allow_break,
                types=(types or {}).copy(),
            ):
                return False
        return True

    def _emit_cps_match_statement(
        self, node, suffix, function, on_fallthrough, cleanup, parent_frame, on_break, on_continue=None
    ):
        staged_identifier = node.value.type == ASTType.IDENTIFIER and str(node.value.value).startswith(
            ".sigil.effect.match.subject."
        )
        if not staged_identifier and any(
            (len(arm.children) == 3 or arm.metadata.get("cps_guarded"))
            and self._cps_effectful_match_guard(node, arm.children[1])
            for arm in node.children
        ):
            name = f".sigil.effect.match.subject.{len(self.module.globals)}"
            subject_type = self._node_semantic_type(node.value)
            identifier = ASTNode(ASTType.IDENTIFIER, name, token=node.value.token)
            binding = ASTNode(ASTType.VARIABLE_DECLARATION, ASTDeclaration(name, None), [node.value])
            for item in (identifier, binding):
                self._synthetic_node_types[id(item)] = subject_type
                self._analysis["node_types"][id(item)] = subject_type
            matched = ASTNode(ASTType.MATCH_STATEMENT, identifier, node.children, node.token)
            self._emit_cps_sequence(
                [binding, matched, *suffix],
                function,
                on_fallthrough,
                cleanup=cleanup,
                parent_frame=parent_frame,
                on_break=on_break,
                on_continue=on_continue,
            )
            return
        subject_type = self._node_semantic_type(node.value)
        subject = self._emit_expression(node.value)
        subject_owned = self._match_subject_is_owned(node.value)
        saved_locals, saved_types = self._locals, self._local_semantic_types
        saved_options, saved_lists, saved_classes = self._option_locals, self._list_locals, self._class_locals
        for index, arm in enumerate(node.children):
            pattern = arm.children[0]
            matched = self._builder.function.append_basic_block(f"effect_match_statement_{index}")
            next_arm = self._builder.function.append_basic_block(f"effect_match_statement_next_{index}")
            self._builder.cbranch(self._emit_match_pattern(pattern, subject, subject_type), matched, next_arm)
            self._builder.position_at_end(matched)
            self._locals, self._local_semantic_types = dict(saved_locals), dict(saved_types)
            self._option_locals, self._list_locals, self._class_locals = (
                saved_options.copy(),
                saved_lists.copy(),
                saved_classes.copy(),
            )
            binding_snapshot = self._cleanup_snapshot()
            self._emit_match_bindings(pattern, subject, subject_type)
            if arm.metadata.get("cps_arm") and not arm.metadata.get("cps_guarded"):
                if subject_owned:
                    self._release_managed(subject, subject_type)
                self._emit_cps_sequence(
                    [*arm.children[1:], *suffix],
                    function,
                    on_fallthrough,
                    cleanup=cleanup,
                    parent_frame=parent_frame,
                    on_break=on_break,
                    on_continue=on_continue,
                )
                self._locals, self._local_semantic_types = saved_locals, saved_types
                self._option_locals, self._list_locals, self._class_locals = saved_options, saved_lists, saved_classes
                self._builder.position_at_end(next_arm)
                continue
            guarded = arm.metadata.get("cps_guarded") or len(arm.children) == 3
            if guarded and self._cps_effectful_match_guard(node, arm.children[1]):
                self._emit_cps_guarded_match_statement_arm(
                    node, index, suffix, function, on_fallthrough, cleanup, parent_frame, on_break, on_continue
                )
                self._locals, self._local_semantic_types = saved_locals, saved_types
                self._option_locals, self._list_locals, self._class_locals = saved_options, saved_lists, saved_classes
                self._builder.position_at_end(next_arm)
                continue
            if guarded:
                guard = self._emit_expression(arm.children[1])
                guarded = self._builder.function.append_basic_block(f"effect_match_statement_guard_{index}")
                rejected = self._builder.function.append_basic_block(f"effect_match_statement_rejected_{index}")
                self._builder.cbranch(guard, guarded, rejected)
                self._builder.position_at_end(rejected)
                self._release_tracked_since(binding_snapshot)
                self._builder.branch(next_arm)
                self._builder.position_at_end(guarded)
            if subject_owned:
                self._release_managed(subject, subject_type)
            if arm.metadata.get("cps_guarded"):
                self._emit_cps_sequence(
                    [*arm.children[2:], *suffix],
                    function,
                    on_fallthrough,
                    cleanup=cleanup,
                    parent_frame=parent_frame,
                    on_break=on_break,
                    on_continue=on_continue,
                )
                self._locals, self._local_semantic_types = saved_locals, saved_types
                self._option_locals, self._list_locals, self._class_locals = saved_options, saved_lists, saved_classes
                self._builder.position_at_end(next_arm)
                continue
            result = arm.children[-1]
            if result.type in {ASTType.PERFORM_EXPRESSION, ASTType.CALL_EXPRESSION}:
                remaining = [result, *suffix]
            else:
                value = self._emit_expression(result)
                if not self._effect_value_is_borrowed(result):
                    self._release_managed(value, self._node_semantic_type(result))
                remaining = suffix
            self._emit_cps_sequence(
                remaining,
                function,
                on_fallthrough,
                cleanup=cleanup,
                parent_frame=parent_frame,
                on_break=on_break,
                on_continue=on_continue,
            )
            self._locals, self._local_semantic_types = saved_locals, saved_types
            self._option_locals, self._list_locals, self._class_locals = saved_options, saved_lists, saved_classes
            self._builder.position_at_end(next_arm)
        if subject_owned:
            self._release_managed(subject, subject_type)
        trap = self.module.globals.get("llvm.trap") or ir.Function(
            self.module, ir.FunctionType(ir.VoidType(), ()), name="llvm.trap"
        )
        self._builder.call(trap, ())
        self._builder.unreachable()

    def _cps_match_supported(self, node, names, result_type):
        if (
            node.type != ASTType.MATCH_EXPRESSION
            or self._node_semantic_type(node) != result_type
            or not self._cps_supported_operation_result(self._node_semantic_type(node.value))
            or not (
                self._handle_computation_is_pure(node.value)
                or node.value.type == ASTType.PERFORM_EXPRESSION
                and all(self._handle_computation_is_pure(argument) for argument in node.value.children)
            )
            or not node.children
            or all(
                self._handle_computation_is_pure(arm.children[-1])
                and (len(arm.children) != 3 or self._handle_computation_is_pure(arm.children[1]))
                for arm in node.children
            )
        ):
            return False
        for arm in node.children:
            pattern = arm.children[0]
            if not self._handle_computation_is_pure(pattern):
                return False
            if len(arm.children) == 3 and not (
                self._handle_computation_is_pure(arm.children[1])
                or self._cps_effectful_match_guard(node, arm.children[1])
            ):
                return False
            returned = ASTNode(ASTType.RETURN_STATEMENT, children=[arm.children[-1]], token=arm.token)
            if not self._cps_sequence_supported(
                [returned], names | set(self._pattern_binding_names(pattern)), result_type=result_type
            ):
                return False
        return True

    def _emit_cps_match(self, node, function, cleanup, parent_frame):
        staged_identifier = node.value.type == ASTType.IDENTIFIER and str(node.value.value).startswith(
            ".sigil.effect.match.subject."
        )
        if (
            node.value.type != ASTType.PERFORM_EXPRESSION
            and not staged_identifier
            and any(
                len(arm.children) == 3 and self._cps_effectful_match_guard(node, arm.children[1])
                for arm in node.children
            )
        ):
            name = f".sigil.effect.match.subject.{len(self.module.globals)}"
            subject_type = self._node_semantic_type(node.value)
            identifier = ASTNode(ASTType.IDENTIFIER, name, token=node.value.token)
            binding = ASTNode(ASTType.VARIABLE_DECLARATION, ASTDeclaration(name, None), [node.value])
            matched = ASTNode(ASTType.MATCH_EXPRESSION, identifier, node.children, node.token)
            for item in (identifier, binding):
                self._synthetic_node_types[id(item)] = subject_type
                self._analysis["node_types"][id(item)] = subject_type
            self._synthetic_node_types[id(matched)] = self._node_semantic_type(node)
            self._analysis["node_types"][id(matched)] = self._node_semantic_type(node)
            returned = ASTNode(ASTType.RETURN_STATEMENT, children=[matched], token=node.token)
            self._emit_cps_sequence([binding, returned], function, cleanup=cleanup, parent_frame=parent_frame)
            return
        if node.value.type == ASTType.PERFORM_EXPRESSION:
            name = f".sigil.effect.match.subject.{len(self.module.globals)}"
            subject_type = self._node_semantic_type(node.value)
            identifier = ASTNode(ASTType.IDENTIFIER, name, token=node.value.token)
            binding = ASTNode(ASTType.VARIABLE_DECLARATION, ASTDeclaration(name, None), [node.value])
            matched = ASTNode(ASTType.MATCH_EXPRESSION, identifier, node.children, node.token)
            self._synthetic_node_types[id(identifier)] = subject_type
            self._synthetic_node_types[id(binding)] = subject_type
            self._synthetic_node_types[id(matched)] = self._node_semantic_type(node)
            returned = ASTNode(ASTType.RETURN_STATEMENT, children=[matched], token=node.token)
            self._emit_cps_sequence([binding, returned], function, cleanup=cleanup, parent_frame=parent_frame)
            return
        subject_type = self._node_semantic_type(node.value)
        subject = self._emit_expression(node.value)
        subject_owned = self._match_subject_is_owned(node.value)
        saved_locals, saved_types = self._locals, self._local_semantic_types
        saved_options, saved_lists, saved_classes = self._option_locals, self._list_locals, self._class_locals
        for index, arm in enumerate(node.children):
            pattern = arm.children[0]
            matched = self._builder.function.append_basic_block(f"effect_match_arm_{index}")
            next_arm = self._builder.function.append_basic_block(f"effect_match_next_{index}")
            condition = self._emit_match_pattern(pattern, subject, subject_type)
            self._builder.cbranch(condition, matched, next_arm)
            self._builder.position_at_end(matched)
            self._locals, self._local_semantic_types = dict(saved_locals), dict(saved_types)
            self._option_locals, self._list_locals, self._class_locals = (
                saved_options.copy(),
                saved_lists.copy(),
                saved_classes.copy(),
            )
            binding_snapshot = self._cleanup_snapshot()
            self._emit_match_bindings(pattern, subject, subject_type)
            if len(arm.children) == 3 and self._cps_effectful_match_guard(node, arm.children[1]):
                self._emit_cps_guarded_match_arm(node, index, function, cleanup, parent_frame)
                self._locals, self._local_semantic_types = saved_locals, saved_types
                self._option_locals, self._list_locals, self._class_locals = saved_options, saved_lists, saved_classes
                self._builder.position_at_end(next_arm)
                continue
            if len(arm.children) == 3:
                guard = self._emit_expression(arm.children[1])
                guarded = self._builder.function.append_basic_block(f"effect_match_guard_{index}")
                rejected = self._builder.function.append_basic_block(f"effect_match_guard_rejected_{index}")
                self._builder.cbranch(guard, guarded, rejected)
                self._builder.position_at_end(rejected)
                self._release_tracked_since(binding_snapshot)
                self._builder.branch(next_arm)
                self._builder.position_at_end(guarded)
            if subject_owned:
                self._release_managed(subject, subject_type)
            returned = ASTNode(ASTType.RETURN_STATEMENT, children=[arm.children[-1]], token=arm.token)
            self._emit_cps_sequence([returned], function, cleanup=cleanup, parent_frame=parent_frame)
            self._locals, self._local_semantic_types = saved_locals, saved_types
            self._option_locals, self._list_locals, self._class_locals = saved_options, saved_lists, saved_classes
            self._builder.position_at_end(next_arm)
        if subject_owned:
            self._release_managed(subject, subject_type)
        trap = self.module.globals.get("llvm.trap") or ir.Function(
            self.module, ir.FunctionType(ir.VoidType(), ()), name="llvm.trap"
        )
        self._builder.call(trap, ())
        self._builder.unreachable()
