    fn assertion(self, node: Node) -> Result[bool, CodegenError]:
        let checked = node.children.get(0)
        loop checked.kind == 'Parenthesized':
            checked := checked.children.get(0)
        # A proven assertion still evaluates its condition, and reports nothing.
        if not self.unit.verified_arithmetic.contains(arithmetic_proof_site(node.token, 'assert', 'holds')):
            if checked.kind == 'ChainedComparisonExpression':
                try self.assert_comparisons(node, checked.children.get(0).children, checked.children.get(1).children)
                return Ok(false)
            if self.comparison_assertion(checked):
                try self.assert_comparisons(node, [checked], checked.children)
                return Ok(false)
            let message = self.assertion_message(node.token, node.children.get(1))
            let condition = try self.condition(checked)
            let label = self.next_label()
            self.lines.append(`    br i1 {condition}, label %assert_ready{label}, label %assert_failed{label}`)
            self.lines.append(`assert_failed{label}:`)
            self.lines.append(`    call void @sigil_assert_fail(ptr @{message})`)
            self.lines.append('    unreachable')
            self.lines.append(`assert_ready{label}:`)
            return Ok(false)
        let _ = try self.condition(checked)
        return Ok(false)

    # A comparison whose two operands a report can show. Junctions collapse as a whole.
    fn comparison_assertion(self, node: Node) -> bool:
        if node.kind not in ['BinaryExpression', 'LogicalExpression'] or node.token.kind not in ['==', '!=', '<', '<=', '>', '>=']:
            return false
        if self.node_kind(node) != 'bool':
            return false
        return not junction_kind(self.node_kind(node.children.get(0))) and not junction_kind(self.node_kind(node.children.get(1)))

    # Each operand is evaluated once. A chain stops at the first pair that fails,
    # reports that pair and leaves the later operands alone.
    fn assert_comparisons(self, node: Node, operators: list[Node], operands: list[Node]) -> Result[None, CodegenError]:
        let start = self.managed_slots.len()
        let lhs = operands.get(0)
        let left = self.hold_argument(try self.expression(lhs))
        for index in 0..operators.len():
            let rhs = operands.get(index + 1)
            let right = self.hold_argument(try self.expression(rhs))
            let operator = operators.get(index)
            let passed = try self.compare_values(operator, lhs, left, rhs, right)
            let label = self.next_label()
            self.lines.append(`    br i1 {passed}, label %assert_ready{label}, label %assert_failed{label}`)
            self.lines.append(`assert_failed{label}:`)
            self.begin_assertion_report(node)
            try self.print_assertion_value('  left:  ', left, lhs)
            try self.print_assertion_value('  right: ', right, rhs)
            if operator.token.kind == '==':
                self.print_first_difference(left, right)
            self.finish_assertion_report()
            self.lines.append(`assert_ready{label}:`)
            if index + 1 < operators.len():
                # The right operand becomes the left operand of the next comparison.
                let next = Operand { ...right, value: self.retain(right), owned: self.needs_storage(right.kind) }
                self.release_temporaries(start)
                lhs := rhs
                left := self.hold_argument(next)
        self.release_temporaries(start)
        return Ok(None)

    fn print_first_difference(self, left: Operand, right: Operand) -> None:
        if refinement_storage(left.kind) == 'string' and refinement_storage(right.kind) == 'string':
            self.native_declarations.set('sigil_assert_string_difference',
                                         'declare void @sigil_assert_string_difference(ptr, ptr)')
            self.lines.append(`    call void @sigil_assert_string_difference(ptr {left.value}, ptr {right.value})`)
        else if left.kind == right.kind and self.layouts.reference_family(left.kind) == 'list':
            let element = list_element(left.kind)
            let printer = self.reportable_assertion_value(element, {}) ? self.text_printer(element) : 'null'
            self.native_declarations.set('sigil_assert_list_difference',
                                         'declare void @sigil_assert_list_difference(ptr, ptr, ptr)')
            self.lines.append(`    call void @sigil_assert_list_difference(ptr {left.value}, ptr {right.value}, ptr {printer})`)

    fn assert_matches(self, node: Node) -> Result[Operand, CodegenError]:
        let source = node.children.get(0)
        let start = self.managed_slots.len()
        let value = self.hold_argument(try self.expression(source))
        let label = self.next_label()
        # The assertion has no arm body. Check all prefixes and lengths,
        # but never materialize a list slice for a discarded rest binding.
        let rests: list[ListRestBinding] = []
        try self.test_pattern(node.children.get(1), value, `assert_failed{label}`, {}, rests)
        self.lines.append(`    br label %assert_ready{label}`)
        self.lines.append(`assert_failed{label}:`)
        self.begin_assertion_report(node)
        try self.print_assertion_value('  value:   ', value, source)
        let pattern = self.source_text(node.children.get(2).token, node.children.get(3).token)
        self.assertion_label(`  pattern: {pattern}\n`)
        self.finish_assertion_report()
        self.lines.append(`assert_ready{label}:`)
        self.release_temporaries(start)
        return Ok(Operand { kind: 'none', value: '0' })

    # The source text and the position, and the message of the program under them.
    fn assertion_message(self, token: Token, end: Node) -> string:
        let filename = self.diagnostic_filename(self.unit.filename)
        if self.layouts.testing:
            let directory = match path.absolute('.'):
                Ok(cwd) => cwd
                Err(_) => ''
            let relative = path.relative(self.unit.filename, directory)
            filename := relative is string and relative != '..' and not relative.starts_with('../') ? relative : self.unit.filename
        let text = `{self.source_text(token, end.token)}\n  --> {filename}:{token.line}:{token.column}`
        if end.children.len() > 0:
            let written = match decode_text(end.children.get(0).value):
                Ok(decoded) => decoded
                Err(_) => end.children.get(0).value
            text := `{text}\n  message: {written}`
        let message = `.assert.{encoding.hex(encoding.utf8(text))}`
        self.constants.set(message, text)
        return message

    fn begin_assertion_report(self, node: Node) -> None:
        let message = self.assertion_message(node.token, node.children.get(node.children.len() - 1))
        self.native_declarations.set('sigil_assert_report', 'declare void @sigil_assert_report(ptr)')
        self.lines.append(`    call void @sigil_assert_report(ptr @{message})`)

    fn assertion_label(self, text: string) -> None:
        let label = `.assert.label.{encoding.hex(encoding.utf8(text))}`
        self.constants.set(label, text)
        self.native_declarations.set('sigil_assert_label', 'declare void @sigil_assert_label(ptr)')
        self.lines.append(`    call void @sigil_assert_label(ptr @{label})`)

    # An opaque value shows its type.
    fn print_assertion_value(self, label: string, value: Operand, node: Node) -> Result[None, CodegenError]:
        if not self.reportable_assertion_value(value.kind, {}):
            self.assertion_label(`{label}<{self.unit.analysis.records.shown(value.kind)}>\n`)
            return Ok(None)
        self.assertion_label(label)
        let content = try self.format_text(value, node)
        self.native_declarations.set('sigil_assert_value', 'declare void @sigil_assert_value(ptr)')
        self.lines.append(`    call void @sigil_assert_value(ptr {content.value})`)
        self.release(content)
        return Ok(None)

    fn finish_assertion_report(self) -> None:
        self.native_declarations.set('sigil_assert_abort', 'declare void @sigil_assert_abort()')
        self.lines.append('    call void @sigil_assert_abort()')
        self.lines.append('    unreachable')

    fn reportable_assertion_value(self, kind: string, seen: set[string]) -> bool:
        if scalar(kind) or kind in ['none', 'complex'] or matrix_element_kind(kind) != '':
            return true
        let instance = self.layouts.object_layout(kind)
        if instance is LoweredClass:
            return instance.method('to_string') is None or instance.text_method() is ClassLayout
        if self.layouts.protocol_layout(kind) is LoweredProtocol:
            return self.supports_protocol_text(kind, seen)
        if not seen.add(kind):
            return true
        let record_layout = self.layouts.record_layout(kind)
        if record_layout is LoweredRecord:
            for field in record_layout.fields:
                if not self.reportable_assertion_value(field.kind, seen):
                    return false
            return true
        let enumeration = self.layouts.enum_layout(kind)
        if enumeration is EnumLayout:
            for variant in enumeration.variants:
                if not self.reportable_assertion_value(enumeration.records.get(variant, ''), seen):
                    return false
            return true
        let parts = match self.layouts.reference_family(kind):
            'list' => [list_element(kind)]
            'map' => map_parts(kind)
            'set' => [set_element(kind)]
            'array' => [array_parts(kind).get(0)]
            'tuple' => [variadic_tuple_element(kind)]
            _ => fixed_tuple_kind(kind) ? tuple_parts(kind) : tagged_parts(kind)
        if parts.len() == 0:
            return false
        for part in parts:
            if not self.reportable_assertion_value(part, seen):
                return false
        return true
