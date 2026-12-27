    fn cast_refinement(self, node: Node, kind: string) -> Result[Operand, CodegenError]:
        let layout = self.unit.analysis.records.refinements.get(kind)
        if layout is not RefinementLayout:
            return Err(unsupported(node))
        let child = node.children.get(0)
        let argument = child.kind == 'NamedArgument' ? child.children.get(0) : child
        let raw = refinement_storage(kind)
        let converted = try self.convert(try self.expression(argument), raw, argument)
        let checks: list[RefinementLayout] = [layout]
        let parent = self.unit.analysis.records.refinements.get(layout.parent)
        loop parent is RefinementLayout:
            checks.append(parent)
            parent := self.unit.analysis.records.refinements.get(parent.parent)
        let caller = self.contract_text(self.contract_location(node.token))
        let origin = self.contract_text('value')
        let blame = self.contract_text('conversion')
        let index = checks.len()
        loop index > 0:
            index -= 1
            let entry = checks.get(index)
            let predicate = entry.predicate
            if predicate is not Signature:
                return Err(unsupported(node))
            let owner = self.layouts.modules.get(predicate.module_name)
            if owner is not CompileUnit:
                return Err(unsupported(node))
            let token = entry.node.children.get(1).token
            let place = self.refinement_location(owner.filename, token)
            let report = self.contract_text(`{layout.source_name} requires {entry.clause}\n  --> {place}`)
            let callee = symbol(predicate.module_name, predicate.name)
            let holds = self.output(`call i1 {callee}({self.layouts.llvm_type(raw)} {converted.value})`)
            let branch = self.next_label()
            self.lines.append(`    br i1 {holds}, label %refined{branch}, label %refinement_failed{branch}`)
            self.lines.append(`refinement_failed{branch}:`)
            self.native_declarations.set('sigil_contract_fail', 'declare void @sigil_contract_fail(ptr, ptr, ptr, ptr)')
            self.lines.append(`    call void @sigil_contract_fail(ptr {report}, ptr {origin}, ptr {caller}, ptr {blame})`)
            self.lines.append('    unreachable')
            self.lines.append(`refined{branch}:`)
        return Ok(Operand { ...converted, kind: kind })

    fn refinement_location(self, filename: string, token: Token) -> string:
        let entry = self.layouts.modules.get('$entry')
        if entry is CompileUnit and not filename.starts_with('<std>/'):
            let relative = path.relative(filename, path.parent(entry.filename)) ?? filename
            return `{relative}:{token.line}:{token.column}`
        return `{filename}:{token.line}:{token.column}`
