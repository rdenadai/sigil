    fn assert_value_comparison(self, node: Node, operation: string) -> Result[Operand, CodegenError]:
        let lhs = node.children.get(0)
        let rhs = node.children.get(1)
        let start = self.managed_slots.len()
        let left = self.hold_argument(try self.expression(lhs))
        let right = self.hold_argument(try self.expression(rhs))
        let token = Token { ...node.token, kind: operation, value: operation }
        let compared = Node('LogicalExpression', operation, token, [lhs, rhs])
        let passed = try self.compare_values(compared, lhs, left, rhs, right)
        let label = self.next_label()
        self.lines.append(`    br i1 {passed}, label %assert_ready{label}, label %assert_failed{label}`)
        self.lines.append(`assert_failed{label}:`)
        self.begin_assertion_report(node)
        if self.reportable_assertion_value(left.kind, {}) and self.reportable_assertion_value(right.kind, {}):
            try self.print_assertion_value('  left:  ', left, lhs)
            try self.print_assertion_value('  right: ', right, rhs)
        return Ok(self.finish_assertion_report(label, start))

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
        if self.reportable_assertion_value(value.kind, {}):
            try self.print_assertion_value('  value:   ', value, source)
        let pattern = self.source_text(node.children.get(2).token, node.children.get(3).token)
        self.assertion_label(`  pattern: {pattern}\n`)
        return Ok(self.finish_assertion_report(label, start))

    fn begin_assertion_report(self, node: Node) -> None:
        let message = self.assertion_message(node.token, node.children.get(node.children.len() - 1).token)
        self.native_declarations.set('sigil_assert_report', 'declare void @sigil_assert_report(ptr)')
        self.lines.append(`    call void @sigil_assert_report(ptr @{message})`)

    fn assertion_label(self, text: string) -> None:
        let label = `.assert.label.{encoding.hex(encoding.utf8(text))}`
        self.constants.set(label, text)
        self.native_declarations.set('sigil_assert_label', 'declare void @sigil_assert_label(ptr)')
        self.lines.append(`    call void @sigil_assert_label(ptr @{label})`)

    fn print_assertion_value(self, label: string, value: Operand, node: Node) -> Result[None, CodegenError]:
        self.assertion_label(label)
        let content = try self.format_text(value, node)
        self.lines.append(`    call void @sigil_print_string(ptr {content.value})`)
        self.release(content)
        return Ok(None)

    fn finish_assertion_report(self, label: string, start: int64) -> Operand:
        self.native_declarations.set('sigil_assert_abort', 'declare void @sigil_assert_abort()')
        self.lines.append('    call void @sigil_assert_abort()')
        self.lines.append('    unreachable')
        self.lines.append(`assert_ready{label}:`)
        self.release_temporaries(start)
        return Operand { kind: 'none', value: '0' }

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
