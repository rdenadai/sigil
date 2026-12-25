"""Normalize CPS blocks to preserve evaluated prefixes across a suspension."""

from src.analyzer.contracts.loops import checks_of
from src.analyzer.types import BOOL, BYTE, FLOAT32, FLOAT64, INT8, INT32, INT64, JunctionType
from src.parser.schema import ASTDeclaration, ASTNode, ASTType

from .junctions import JunctionCPSCodegenMixin
from .statement_values import StatementValueCPSCodegenMixin
from .statements import StatementCPSCodegenMixin as StatementCPSCodegenMixin
from .surface import DROPPED_VALUES, SurfaceCPSCodegenMixin
from .wrappers import WrapperCPSCodegenMixin


_COMPOUND_SCALARS = {BYTE, INT8, INT32, INT64, FLOAT32, FLOAT64}


class NormalizeCPSCodegenMixin(
    WrapperCPSCodegenMixin, StatementValueCPSCodegenMixin, SurfaceCPSCodegenMixin, JunctionCPSCodegenMixin
):
    def _cps_stage_assignment_target(self, statement):
        """Read what an assignment needs from its target before a value that suspends, as other functions do."""
        if (
            statement.type != ASTType.ASSIGNMENT_EXPRESSION
            or "cps_target_read" in statement.metadata
            or all(
                self._handle_computation_is_pure(part)
                for part in (statement.children[1], statement.children[0].metadata.get("junction_receiver_expression"))
                if part is not None
            )
        ):
            return [statement]
        staged = []
        target, value = statement.children
        metadata = {**statement.metadata, "cps_target_read": True}
        position = self._cps_surface_number()

        def stage(name, expression):
            kind = self._node_semantic_type(expression)
            identifier = ASTNode(ASTType.IDENTIFIER, name, token=expression.token)
            binding = ASTNode(ASTType.VARIABLE_DECLARATION, ASTDeclaration(name, None), [expression], expression.token)
            for item in (identifier, binding):
                self._synthetic_node_types[self._keep_synthetic_node(item)] = kind
                self._analysis["node_types"][self._keep_synthetic_node(item)] = kind
            staged.append(binding)
            return identifier

        holder = target.metadata.get("junction_receiver_expression")
        variable = target.metadata.get("junction_receiver_symbol")
        if variable is not None and self._cps_replaced_variable(variable):
            holder = self._cps_variable_read(variable, target.value, target.token)
        if holder is not None:
            kind = self._node_semantic_type(target)
            if variable is None:
                # The value of `a.b += c` on an object reads the holder by the name that the target gives it.
                held = {**target.metadata, "junction_receiver_expression": stage(str(target.value), holder)}
                target = ASTNode(target.type, f"{target.value}.target", target.children, target.token, held)
            else:
                read = stage(f".sigil.effect.target.holder.{position}", holder)
                held = {**target.metadata, "junction_receiver_expression": read}
                target = ASTNode(target.type, target.value, target.children, target.token, held)
            self._synthetic_node_types[self._keep_synthetic_node(target)] = kind
            self._analysis["node_types"][self._keep_synthetic_node(target)] = kind
        operator = statement.token.value if statement.token is not None else "="
        if operator not in {"=", ":="} and self._node_semantic_type(target) in _COMPOUND_SCALARS:
            metadata["compound_operand"] = stage(f".sigil.effect.target.operand.{position}", target)
        elif metadata.get("junction_member_write_operator", ":=") != ":=":
            metadata["compound_operand"] = stage(f".sigil.effect.target.operand.{position}", target)
        if not staged:
            return [statement]
        rewritten = ASTNode(statement.type, statement.value, [target, value], statement.token, metadata)
        self._synthetic_node_types[self._keep_synthetic_node(rewritten)] = self._node_semantic_type(statement)
        self._analysis["node_types"][self._keep_synthetic_node(rewritten)] = self._node_semantic_type(statement)
        return [*staged, rewritten]

    def _cps_normalize_block(self, statements, path=""):
        body = []
        changed = False
        for index, statement in enumerate(statements):
            position = f"{path}.{index}" if path else str(index)
            if statement.type in DROPPED_VALUES:
                # The surface pass binds these values, but not in a block that holds nothing else to rewrite.
                self._cps_surface_bind(statement, body)
                changed = True
                continue
            *staged, statement = self._cps_stage_assignment_target(statement)
            body.extend(staged)
            changed |= bool(staged)
            replacement = self._cps_normalize_rest(statement, position)
            if replacement is not None:
                body.extend(replacement)
                changed = True
                continue
            replacement = self._cps_normalize_control_statement(statement, position)
            if replacement is not None:
                body.extend(replacement)
                changed = True
                continue
            if statement.type == ASTType.CONDITIONAL_STATEMENT:
                arms = []
                needs_expansion = any(
                    arm.type == ASTType.ELSE_IF_STATEMENT
                    and isinstance(arm.value, ASTNode)
                    and arm.value.type != ASTType.PERFORM_EXPRESSION
                    and (
                        not self._handle_computation_is_pure(arm.value)
                        or isinstance(self._node_semantic_type(arm.value), JunctionType)
                    )
                    for arm in statement.children[1:]
                )
                expanded = self._cps_conditional_arms(statement) if needs_expansion else None
                arm_changed = expanded is not None
                for arm_index, arm in enumerate(expanded if arm_changed else statement.children):
                    statements_in_arm, normalized = self._cps_normalize_block(arm.children, f"{position}.{arm_index}")
                    arms.append(
                        ASTNode(arm.type, arm.value, statements_in_arm, arm.token, dict(arm.metadata))
                        if normalized
                        else arm
                    )
                    arm_changed |= normalized
                condition = arms[0].value if arms else None
                condition_bindings = None
                if isinstance(condition, ASTNode) and condition.type != ASTType.PERFORM_EXPRESSION:
                    name = f".sigil.effect.condition.{position}"
                    binding = ASTNode(ASTType.VARIABLE_DECLARATION, ASTDeclaration(name, None), [condition])
                    self._synthetic_node_types[self._keep_synthetic_node(binding)] = BOOL
                    self._analysis["node_types"][self._keep_synthetic_node(binding)] = BOOL
                    condition_bindings = self._cps_normalize_statement(binding, f"{position}.condition")
                    if condition_bindings is None and (
                        self._cps_effectful_call(condition) is not None
                        or self._cps_performed_expression(condition) is not None
                        or isinstance(self._node_semantic_type(condition), JunctionType)
                    ):
                        condition_bindings = [binding]
                    if condition_bindings is not None:
                        identifier = ASTNode(ASTType.IDENTIFIER, name, token=condition.token)
                        self._synthetic_node_types[self._keep_synthetic_node(identifier)] = BOOL
                        self._analysis["node_types"][self._keep_synthetic_node(identifier)] = BOOL
                        arm = arms[0]
                        arms[0] = ASTNode(arm.type, identifier, arm.children, arm.token, dict(arm.metadata))
                        arm_changed = True
                if arm_changed:
                    body.extend(condition_bindings or ())
                    body.append(
                        ASTNode(statement.type, statement.value, arms, statement.token, dict(statement.metadata))
                    )
                    changed = True
                    continue
            if statement.type in {ASTType.FOR_STATEMENT, ASTType.LOOP_STATEMENT}:
                start = len(statement.value) + 1 if statement.type == ASTType.FOR_STATEMENT else 0
                rewritten, normalized = self._cps_normalize_block(statement.children[start:], position)
                if (
                    statement.type == ASTType.LOOP_STATEMENT
                    and isinstance(statement.value, ASTNode)
                    and statement.value.type != ASTType.PERFORM_EXPRESSION
                    and (
                        not self._handle_computation_is_pure(statement.value)
                        or isinstance(self._node_semantic_type(statement.value), JunctionType)
                    )
                ):
                    name = f".sigil.effect.loop.condition.{position}"
                    binding = ASTNode(ASTType.VARIABLE_DECLARATION, ASTDeclaration(name, None), [statement.value])
                    self._synthetic_node_types[self._keep_synthetic_node(binding)] = BOOL
                    self._analysis["node_types"][self._keep_synthetic_node(binding)] = BOOL
                    staged = self._cps_normalize_statement(binding, f"{position}.condition")
                    if staged is None and (
                        self._cps_effectful_call(statement.value) is not None
                        or isinstance(self._node_semantic_type(statement.value), JunctionType)
                    ):
                        staged = [binding]
                    if staged is not None:
                        identifier = ASTNode(ASTType.IDENTIFIER, name, token=statement.value.token)
                        self._synthetic_node_types[self._keep_synthetic_node(identifier)] = BOOL
                        self._analysis["node_types"][self._keep_synthetic_node(identifier)] = BOOL
                        checks = checks_of(statement)
                        taken = ASTNode(ASTType.IF_STATEMENT, identifier, rewritten[len(checks) :])
                        skipped = ASTNode(ASTType.ELSE_STATEMENT, children=[ASTNode(ASTType.BREAK_STATEMENT)])
                        branch = ASTNode(ASTType.CONDITIONAL_STATEMENT, children=[taken, skipped])
                        body.append(
                            ASTNode(ASTType.LOOP_STATEMENT, children=[*checks, *staged, branch], token=statement.token)
                        )
                        changed = True
                        continue
                if statement.type == ASTType.FOR_STATEMENT:
                    staged = self._cps_normalize_for_iterable(statement, rewritten, position, start)
                    if staged is not None:
                        body.extend(staged)
                        changed = True
                        continue
                if normalized:
                    body.append(
                        ASTNode(
                            statement.type,
                            statement.value,
                            [*statement.children[:start], *rewritten],
                            statement.token,
                            dict(statement.metadata),
                        )
                    )
                    changed = True
                    continue
            if statement.type == ASTType.TRY_STATEMENT:
                rewritten = self._cps_normalize_try(statement, position)
                if rewritten is not None:
                    body.extend(rewritten)
                    changed = True
                    continue
            body.append(statement)
        return body, changed

    def _emit_normalized_cps_entry(self, node, function, signature, argument_offset):
        existing_types = set(self._synthetic_node_types)
        previous_return_type = getattr(self, "_cps_normalizing_return_type", None)
        self._cps_normalizing_return_type = signature.returns
        try:
            # A function of a handler also reads the locals of the function around it, which has such names too.
            path = str(len(self.module.globals)) if node.metadata.get("cps_environments") else ""
            body, changed = self._cps_normalize_block(node.children, path)
            if not changed:
                return False
            transformed = ASTNode(
                ASTType.FUNCTION_DECLARATION,
                node.value,
                body,
                node.token,
                {
                    **{key: node.metadata[key] for key in ("cps_clause", "cps_environments") if key in node.metadata},
                    "cps_normalized": True,
                },
            )
            if self._emit_sequence_cps_entry(transformed, function, signature, argument_offset):
                node.metadata["cps_normalized"] = True
                return True
        finally:
            self._cps_normalizing_return_type = previous_return_type
            for node_id in self._synthetic_node_types.keys() - existing_types:
                self._analysis["node_types"].pop(node_id, None)
                del self._synthetic_node_types[node_id]
        return False
