"""CPS match arms for effectful results selected by a pure subject."""

from llvmlite import ir

from src.analyzer.type_parts import live_arms
from src.analyzer.types import BOOL, OptionType, can_assign
from src.parser.schema import ASTDeclaration, ASTNode, ASTType


# Statements that a caller makes around the result of an arm.
_ARM_STATEMENTS = {ASTType.ASSIGNMENT_EXPRESSION, ASTType.RETURN_STATEMENT, ASTType.VARIABLE_DECLARATION}


class MatchCPSCodegenMixin:
    def _cps_match_arm_statements(self, statement, position):
        """Normalize an arm statement, first binding the interpolations of an effectful template it uses.

        The surface pass binds such interpolations before a statement, but an arm result or a guard only
        becomes a statement here. The rewrite works on a copy, because the caller may use the statement as it is.

        The check of a form and its output ask for the same arm. Both use the first result, because an arm
        that holds another match would otherwise double the work with each level.
        """
        arm = statement.children[-1] if statement.type in _ARM_STATEMENTS else statement
        key = id(arm), position, self._cps_normalizing_return_type, *self._type_substitutions.items()
        if key not in self._cps_arm_forms:
            # The arm is in the value to keep its id in use.
            self._cps_arm_forms[key] = arm, self._cps_new_arm_statements(statement, position)
        staged = self._cps_arm_forms[key][1]
        return None if staged is None else list(staged)

    def _cps_new_arm_statements(self, statement, position):
        copy = ASTNode(
            statement.type, statement.value, list(statement.children), statement.token, dict(statement.metadata)
        )
        kind = self._node_semantic_type(statement)
        self._synthetic_node_types[self._keep_synthetic_node(copy)] = kind
        self._analysis["node_types"][self._keep_synthetic_node(copy)] = kind
        statements = self._cps_surface_statement(copy)
        if len(statements) == 1:
            statements = [statement]
        staged, changed = self._cps_normalize_block(statements, position)
        return staged if changed or len(statements) > 1 else None

    def _cps_live_arms(self, node):
        """Return the arms that this specialization can run, each with its place among all of them."""
        live = {id(arm) for arm in live_arms(node, self._type_substitutions)}
        return [(index, arm) for index, arm in enumerate(node.children) if id(arm) in live]

    def _cps_match_statement_body(self, result, position):
        if result.type == ASTType.ABORT_EXPRESSION:
            return self._cps_normalize_statement(result, position) or [result]
        if result.type in {ASTType.PERFORM_EXPRESSION, ASTType.CALL_EXPRESSION, ASTType.ASSIGNMENT_EXPRESSION}:
            return self._cps_match_arm_statements(result, position) or [result]
        if self._handle_computation_is_pure(result):
            return None
        binding = self._cps_match_discard(result, position)
        return self._cps_match_arm_statements(binding, position) or [binding]

    def _cps_match_discard(self, result, position):
        """Bind the value of an arm that a `match` statement drops, so that its frame releases it."""
        name = f".sigil.effect.match.discard.{position}"
        binding = ASTNode(ASTType.VARIABLE_DECLARATION, ASTDeclaration(name, None), [result], result.token)
        self._cps_surface_type(binding, self._node_semantic_type(result))
        return binding

    def _cps_match_binding_statement(self, statement, name):
        expression = statement.children[0]
        kind = self._node_semantic_type(statement)
        arms = []
        for index, arm in enumerate(live_arms(expression, self._type_substitutions)):
            identifier = ASTNode(ASTType.IDENTIFIER, name, token=arm.token)
            self._synthetic_node_types[self._keep_synthetic_node(identifier)] = kind
            self._analysis["node_types"][self._keep_synthetic_node(identifier)] = kind
            result = arm.children[-1]
            assignment = ASTNode(ASTType.ASSIGNMENT_EXPRESSION, children=[identifier, result])
            guarded = len(arm.children) == 3
            body = (
                self._cps_match_statement_body(result, f"{name}.arm.{index}")
                if result.type == ASTType.ABORT_EXPRESSION
                else self._cps_match_arm_statements(assignment, f"{name}.arm.{index}") or [assignment]
            )
            if len(body) == 1 and body[0] is assignment and not self._handle_computation_is_pure(arm.children[-1]):
                temporary = f"{name}.arm.{index}"
                reference = ASTNode(ASTType.IDENTIFIER, temporary, token=arm.token)
                binding = ASTNode(
                    ASTType.VARIABLE_DECLARATION, ASTDeclaration(temporary, None), [arm.children[-1]], arm.token
                )
                for item in (reference, binding):
                    self._synthetic_node_types[self._keep_synthetic_node(item)] = kind
                    self._analysis["node_types"][self._keep_synthetic_node(item)] = kind
                body = [
                    *(self._cps_normalize_statement(binding, temporary) or [binding]),
                    ASTNode(ASTType.ASSIGNMENT_EXPRESSION, children=[identifier, reference]),
                ]
            arms.append(
                ASTNode(
                    ASTType.MATCH_ARM,
                    children=[*arm.children[:-1], *body],
                    token=arm.token,
                    metadata={"cps_arm": True, "cps_guarded": guarded},
                )
            )
        return ASTNode(ASTType.MATCH_STATEMENT, expression.value, arms, expression.token)

    def _emit_cps_match_tail(self, tail, parent_frame):
        function, names, quiet = tail
        pointer = ir.IntType(8).as_pointer()
        arguments = (parent_frame if parent_frame is not None else ir.Constant(pointer, None),) + tuple(
            self._locals[name] for name in names
        )
        self._cps_return_join(function, arguments, parent_frame, quiet)

    def _cps_match_suffix_liveness(self, suffix):
        """Prune captures only when every lookup in the suffix is explicit."""
        explicit = {
            ASTType.BINARY_EXPRESSION,
            ASTType.BOOLEAN_LITERAL,
            ASTType.CONSTANT_DECLARATION,
            ASTType.IDENTIFIER,
            ASTType.IDENTIFIER_PATTERN,
            ASTType.INTEGER_LITERAL,
            ASTType.MATCH_ARM,
            ASTType.MATCH_STATEMENT,
            ASTType.PERFORM_EXPRESSION,
            ASTType.RETURN_STATEMENT,
            ASTType.STRING_LITERAL,
            ASTType.VARIABLE_DECLARATION,
            ASTType.WILDCARD_PATTERN,
        }
        positions = {id(statement): index for index, statement in enumerate(suffix)}
        last_reads = {}
        for index in range(len(suffix) - 1, -1, -1):
            for node in self._nodes(suffix[index]):
                if (
                    node.type == ASTType.CALL_EXPRESSION
                    and node.value == "print"
                    and self._is_builtin_call("print", node)
                ):
                    continue
                if node.type not in explicit or "cps_match_tail" in node.metadata:
                    return positions, last_reads, index
                if node.type == ASTType.IDENTIFIER:
                    last_reads.setdefault(node.value, index)
        return positions, last_reads, -1

    def _cps_effectful_match_guard(self, node, guard):
        return (
            (
                node.value.type in {ASTType.IDENTIFIER, ASTType.PERFORM_EXPRESSION}
                or self._handle_computation_is_pure(node.value)
            )
            and self._node_semantic_type(guard) == BOOL
            and (
                guard.type == ASTType.PERFORM_EXPRESSION
                and all(self._handle_computation_is_pure(argument) for argument in guard.children)
                or self._cps_effectful_call(guard) is not None
                or self._cps_embedded_conditional(guard)
                or self._cps_normalized_operands(guard) is not None
                or (self._cps_surface_spills(guard) or self._cps_holds_member(guard))
                and self._cps_staged_value_supported(guard)
            )
        )

    def _cps_staged_value_supported(self, value):
        """Report a value whose operations, nested in a template or in each other, can be bound to locals first."""
        prefix = []
        value = self._cps_surface_spill_handles(value, prefix)
        if value is None:
            return False
        binding = ASTNode(ASTType.VARIABLE_DECLARATION, ASTDeclaration("staged", None), [value], value.token)
        self._cps_surface_type(binding, self._node_semantic_type(value))
        prefix.append(binding)
        return all(
            item.type == ASTType.VARIABLE_DECLARATION
            and (
                self._handle_computation_is_pure(item.children[0])
                or item.children[0].type == ASTType.PERFORM_EXPRESSION
                and all(self._handle_computation_is_pure(argument) for argument in item.children[0].children)
                or self._cps_effectful_call(item.children[0]) is not None
                or self._cps_embedded_conditional(item.children[0])
                or item.children[0].type in {ASTType.COALESCE_EXPRESSION, ASTType.SAFE_MEMBER_EXPRESSION}
            )
            for index, statement in enumerate(prefix)
            for item in self._cps_normalize_statement(statement, f"staged.{index}") or [statement]
        )

    def _emit_cps_guarded_match_arm(self, node, index, function, cleanup, parent_frame, tail=None):
        arm = node.children[index]
        guard = arm.children[1]
        name = f".sigil.effect.match.guard.{len(self.module.globals)}"
        identifier = ASTNode(ASTType.IDENTIFIER, name, token=guard.token)
        binding = ASTNode(ASTType.VARIABLE_DECLARATION, ASTDeclaration(name, "bool"), [guard], guard.token)
        remaining = ASTNode(ASTType.MATCH_EXPRESSION, node.value, node.children[index + 1 :], node.token)
        for item in (identifier, binding):
            self._cps_surface_type(item, BOOL)
        self._synthetic_node_types[self._keep_synthetic_node(remaining)] = self._node_semantic_type(node)
        self._analysis["node_types"][self._keep_synthetic_node(remaining)] = self._node_semantic_type(node)
        chosen = ASTNode(ASTType.RETURN_STATEMENT, children=[arm.children[-1]], token=arm.token)
        position = f"match.arm.{node.token.line if node.token else 0}.{node.token.column if node.token else 0}.{index}"
        chosen_body = self._cps_match_arm_statements(chosen, position) or [chosen]
        fallback = ASTNode(ASTType.RETURN_STATEMENT, children=[remaining], token=arm.token)
        if tail is not None:
            fallback.metadata["cps_match_tail"] = tail
        conditional = ASTNode(
            ASTType.CONDITIONAL_STATEMENT,
            children=[
                ASTNode(ASTType.IF_STATEMENT, identifier, chosen_body, arm.token),
                ASTNode(ASTType.ELSE_STATEMENT, children=[fallback]),
            ],
        )
        staged = self._cps_match_arm_statements(binding, name) or [binding]
        self._emit_cps_sequence([*staged, conditional], function, cleanup=cleanup, parent_frame=parent_frame)

    def _emit_cps_guarded_match_statement_arm(
        self,
        node,
        index,
        suffix,
        function,
        on_fallthrough,
        cleanup,
        parent_frame,
        on_break,
        on_continue=None,
        tail=None,
    ):
        arm = node.children[index]
        guard = arm.children[1]
        name = f".sigil.effect.match.guard.{len(self.module.globals)}"
        identifier = ASTNode(ASTType.IDENTIFIER, name, token=guard.token)
        binding = ASTNode(ASTType.VARIABLE_DECLARATION, ASTDeclaration(name, "bool"), [guard], guard.token)
        remaining = ASTNode(ASTType.MATCH_STATEMENT, node.value, node.children[index + 1 :], node.token)
        for item in (identifier, binding):
            self._cps_surface_type(item, BOOL)
        if arm.metadata.get("cps_guarded"):
            body = arm.children[2:]
        else:
            result = arm.children[-1]
            position = f"match.statement.{node.token.line if node.token else 0}.{index}"
            body = self._cps_match_statement_body(result, position)
            if body is None:
                dropped = self._cps_supported_operation_result(self._node_semantic_type(result))
                body = (
                    [self._cps_match_discard(result, position)]
                    if dropped and result.type != ASTType.NONE_LITERAL
                    else []
                )
        chosen = ASTNode(ASTType.IF_STATEMENT, identifier, [*body, *suffix], arm.token)
        fallback = ASTNode(
            ASTType.ELSE_STATEMENT,
            children=[ASTNode(ASTType.RETURN_STATEMENT, metadata={"cps_match_tail": tail})]
            if tail is not None
            else [remaining, *suffix],
        )
        conditional = ASTNode(ASTType.CONDITIONAL_STATEMENT, children=[chosen, fallback])
        staged = self._cps_match_arm_statements(binding, name) or [binding]
        self._emit_cps_sequence(
            [*staged, conditional],
            function,
            on_fallthrough,
            cleanup=cleanup,
            parent_frame=parent_frame,
            on_break=on_break,
            on_continue=on_continue,
        )

    def _cps_match_statement_supported(self, node, names, result_type, allow_fallthrough, allow_break, types):
        subject_type = self._node_semantic_type(node.value)
        # Without an arm the specialization never has a value to match.
        if not self._cps_supported_operation_result(subject_type) or not self._handle_computation_is_pure(node.value):
            return False
        for index, arm in self._cps_live_arms(node):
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
                    branch,
                    names | set(self._pattern_binding_names(pattern)),
                    result_type=result_type,
                    allow_fallthrough=allow_fallthrough,
                    allow_break=allow_break,
                    types=types.copy(),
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
            position = f"match.statement.{node.token.line if node.token else 0}.{index}"
            staged = self._cps_match_statement_body(result, position)
            if staged is None and not self._handle_computation_is_pure(result):
                return False
            if not self._cps_sequence_supported(
                staged or (),
                branch_names,
                result_type=result_type,
                allow_fallthrough=allow_fallthrough,
                allow_break=allow_break,
                types=types.copy(),
            ):
                return False
        return True

    def _emit_cps_match_statement(
        self,
        node,
        suffix,
        function,
        on_fallthrough,
        cleanup,
        parent_frame,
        on_break,
        on_continue=None,
        *,
        pending_tails=None,
        suffix_liveness=None,
    ):
        if pending_tails is None:
            pending_tails = []
            self._emit_cps_match_statement(
                node,
                suffix,
                function,
                on_fallthrough,
                cleanup,
                parent_frame,
                on_break,
                on_continue,
                pending_tails=pending_tails,
                suffix_liveness=suffix_liveness,
            )
            while pending_tails:
                pending_tails.pop()()
            return
        staged_identifier = node.value.type == ASTType.IDENTIFIER and str(node.value.value).startswith(
            ".sigil.effect.match.subject."
        )
        if not staged_identifier and any(
            (arm.metadata.get("cps_guarded") if arm.metadata.get("cps_arm") else len(arm.children) == 3)
            and self._cps_effectful_match_guard(node, arm.children[1])
            for arm in node.children
        ):
            name = f".sigil.effect.match.subject.{len(self.module.globals)}"
            subject_type = self._node_semantic_type(node.value)
            identifier = ASTNode(ASTType.IDENTIFIER, name, token=node.value.token)
            binding = ASTNode(ASTType.VARIABLE_DECLARATION, ASTDeclaration(name, None), [node.value])
            for item in (identifier, binding):
                self._synthetic_node_types[self._keep_synthetic_node(item)] = subject_type
                self._analysis["node_types"][self._keep_synthetic_node(item)] = subject_type
            matched = ASTNode(ASTType.MATCH_STATEMENT, identifier, node.children, node.token)
            self._emit_cps_sequence(
                [binding, matched, *suffix],
                function,
                on_fallthrough,
                cleanup=cleanup,
                parent_frame=parent_frame,
                on_break=on_break,
                on_continue=on_continue,
                pending_join_tails=pending_tails,
                match_suffix_liveness=suffix_liveness,
            )
            return
        subject_type = self._node_semantic_type(node.value)
        subject = self._emit_expression(node.value)
        subject_owned = self._match_subject_is_owned(node.value)
        saved_locals, saved_types = self._locals, self._local_semantic_types
        tracking = self._save_managed_tracking()
        if suffix and not (len(suffix) == 1 and "cps_match_tail" in suffix[0].metadata):
            live = tuple(name for name in saved_locals if not staged_identifier or name != node.value.value)
            if on_fallthrough is None and on_break is None and on_continue is None and cleanup is None:
                if suffix_liveness is None or id(suffix[0]) not in suffix_liveness[0]:
                    suffix_liveness = self._cps_match_suffix_liveness(suffix)
                positions, last_reads, last_opaque = suffix_liveness
                start = positions[id(suffix[0])]
                if start > last_opaque:
                    held = self._cps_clause_holders()
                    live = tuple(name for name in live if name in held or last_reads.get(name, -1) >= start)
            quiet = self._cps_quiet_loop
            post_match, names = self._emit_cps_conditional_tail(
                suffix,
                function,
                on_fallthrough,
                cleanup,
                parent_frame,
                on_break,
                on_continue,
                names=live,
                pending_tails=pending_tails,
                match_suffix_liveness=suffix_liveness,
                quiet=quiet,
            )
            suffix = [ASTNode(ASTType.RETURN_STATEMENT, metadata={"cps_match_tail": (post_match, names, quiet)})]
        for index, arm in self._cps_live_arms(node):
            pattern = arm.children[0]
            guarded = arm.metadata.get("cps_guarded") if arm.metadata.get("cps_arm") else len(arm.children) == 3
            effectful_guard = guarded and self._cps_effectful_match_guard(node, arm.children[1])
            tail = None
            if effectful_guard:
                remaining = ASTNode(ASTType.MATCH_STATEMENT, node.value, node.children[index + 1 :], node.token)
                function_tail, names = self._emit_cps_conditional_tail(
                    [remaining, *suffix], function, on_fallthrough, cleanup, parent_frame, on_break, on_continue
                )
                tail = function_tail, names, None
            matched = self._builder.function.append_basic_block(f"effect_match_statement_{index}")
            next_arm = self._builder.function.append_basic_block(f"effect_match_statement_next_{index}")
            self._builder.cbranch(self._emit_match_pattern(pattern, subject, subject_type), matched, next_arm)
            self._builder.position_at_end(matched)
            self._locals, self._local_semantic_types = dict(saved_locals), dict(saved_types)
            self._restore_managed_tracking(tracking)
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
                self._restore_managed_tracking(tracking)
                self._builder.position_at_end(next_arm)
                continue
            if effectful_guard:
                self._emit_cps_guarded_match_statement_arm(
                    node,
                    index,
                    suffix,
                    function,
                    on_fallthrough,
                    cleanup,
                    parent_frame,
                    on_break,
                    on_continue,
                    tail,
                )
                self._locals, self._local_semantic_types = saved_locals, saved_types
                self._restore_managed_tracking(tracking)
                self._builder.position_at_end(next_arm)
                self._emit_cps_match_tail(tail, parent_frame)
                return
            if guarded:
                guard = self._emit_expression(arm.children[1], BOOL)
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
                self._restore_managed_tracking(tracking)
                self._builder.position_at_end(next_arm)
                continue
            result = arm.children[-1]
            position = f"match.statement.{node.token.line if node.token else 0}.{index}"
            staged = self._cps_match_statement_body(result, position)
            if staged is not None:
                remaining = [*staged, *suffix]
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
            self._restore_managed_tracking(tracking)
            self._builder.position_at_end(next_arm)
        if subject_owned:
            self._release_managed(subject, subject_type)
        trap = self.module.globals.get("llvm.trap") or ir.Function(
            self.module, ir.FunctionType(ir.VoidType(), ()), name="llvm.trap"
        )
        self._builder.call(trap, ())
        self._builder.unreachable()

    def _cps_match_type_fits(self, node, expected):
        kind = self._node_semantic_type(node)
        return kind == expected or isinstance(expected, OptionType) and can_assign(expected, kind)

    def _cps_match_supported(self, node, names, result_type):
        if not self._cps_match_suspends(node, result_type):
            return False
        # The value of an arm goes to the match, whose value may stay in this function.
        returns, self._cps_normalizing_return_type = self._cps_normalizing_return_type, result_type
        try:
            return self._cps_match_arms_supported(node, names, result_type)
        finally:
            self._cps_normalizing_return_type = returns

    def _cps_match_suspends(self, node, result_type):
        """Report a match of `result_type` with an arm that performs, without a check of its arms."""
        return not (
            node.type != ASTType.MATCH_EXPRESSION
            or not self._cps_match_type_fits(node, result_type)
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
        )

    def _cps_match_arms_supported(self, node, names, result_type):
        for index, arm in self._cps_live_arms(node):
            pattern = arm.children[0]
            if not self._handle_computation_is_pure(pattern):
                return False
            if len(arm.children) == 3 and not (
                self._handle_computation_is_pure(arm.children[1])
                or self._cps_effectful_match_guard(node, arm.children[1])
            ):
                return False
            returned = ASTNode(ASTType.RETURN_STATEMENT, children=[arm.children[-1]], token=arm.token)
            position = (
                f"match.arm.{node.token.line if node.token else 0}.{node.token.column if node.token else 0}.{index}"
            )
            statements = self._cps_match_arm_statements(returned, position) or [returned]
            if not self._cps_sequence_supported(
                statements, names | set(self._pattern_binding_names(pattern)), result_type=result_type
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
                self._synthetic_node_types[self._keep_synthetic_node(item)] = subject_type
                self._analysis["node_types"][self._keep_synthetic_node(item)] = subject_type
            self._synthetic_node_types[self._keep_synthetic_node(matched)] = self._node_semantic_type(node)
            self._analysis["node_types"][self._keep_synthetic_node(matched)] = self._node_semantic_type(node)
            returned = ASTNode(ASTType.RETURN_STATEMENT, children=[matched], token=node.token)
            self._emit_cps_sequence([binding, returned], function, cleanup=cleanup, parent_frame=parent_frame)
            return
        if node.value.type == ASTType.PERFORM_EXPRESSION:
            name = f".sigil.effect.match.subject.{len(self.module.globals)}"
            subject_type = self._node_semantic_type(node.value)
            identifier = ASTNode(ASTType.IDENTIFIER, name, token=node.value.token)
            binding = ASTNode(ASTType.VARIABLE_DECLARATION, ASTDeclaration(name, None), [node.value])
            matched = ASTNode(ASTType.MATCH_EXPRESSION, identifier, node.children, node.token)
            self._synthetic_node_types[self._keep_synthetic_node(identifier)] = subject_type
            self._synthetic_node_types[self._keep_synthetic_node(binding)] = subject_type
            self._synthetic_node_types[self._keep_synthetic_node(matched)] = self._node_semantic_type(node)
            returned = ASTNode(ASTType.RETURN_STATEMENT, children=[matched], token=node.token)
            self._emit_cps_sequence([binding, returned], function, cleanup=cleanup, parent_frame=parent_frame)
            return
        subject_type = self._node_semantic_type(node.value)
        subject = self._emit_expression(node.value)
        subject_owned = self._match_subject_is_owned(node.value)
        saved_locals, saved_types = self._locals, self._local_semantic_types
        saved_options, saved_lists, saved_classes = self._option_locals, self._list_locals, self._class_locals
        for index, arm in self._cps_live_arms(node):
            pattern = arm.children[0]
            effectful_guard = len(arm.children) == 3 and self._cps_effectful_match_guard(node, arm.children[1])
            tail = None
            if effectful_guard:
                remaining = ASTNode(ASTType.MATCH_EXPRESSION, node.value, node.children[index + 1 :], node.token)
                self._synthetic_node_types[self._keep_synthetic_node(remaining)] = self._node_semantic_type(node)
                self._analysis["node_types"][self._keep_synthetic_node(remaining)] = self._node_semantic_type(node)
                returned = ASTNode(ASTType.RETURN_STATEMENT, children=[remaining], token=arm.token)
                function_tail, names = self._emit_cps_conditional_tail(
                    [returned], function, None, cleanup, parent_frame, None, None
                )
                tail = function_tail, names, None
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
            if effectful_guard:
                self._emit_cps_guarded_match_arm(node, index, function, cleanup, parent_frame, tail)
                self._locals, self._local_semantic_types = saved_locals, saved_types
                self._option_locals, self._list_locals, self._class_locals = saved_options, saved_lists, saved_classes
                self._builder.position_at_end(next_arm)
                self._emit_cps_match_tail(tail, parent_frame)
                return
            if len(arm.children) == 3:
                guard = self._emit_expression(arm.children[1], BOOL)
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
            position = (
                f"match.arm.{node.token.line if node.token else 0}.{node.token.column if node.token else 0}.{index}"
            )
            statements = self._cps_match_arm_statements(returned, position) or [returned]
            self._emit_cps_sequence(statements, function, cleanup=cleanup, parent_frame=parent_frame)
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
