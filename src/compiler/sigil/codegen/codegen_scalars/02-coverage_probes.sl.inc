    # The probes of `sigil test --cov`: a store of one byte in the bitmap of the run. Nothing is emitted
    # without coverage, or for code outside the selected files.
    fn coverage_sites(self) -> Option[FileSites]:
        let plan = self.layouts.coverage
        if plan is not CoveragePlan:
            return None
        return plan.sites(self.unit.filename)

    fn cover_slot(self, slot: string) -> None:
        self.native_declarations.set('sigil_coverage_bits', '@sigil_coverage_bits = external global ptr')
        let bits = self.output('load ptr, ptr @sigil_coverage_bits')
        let address = self.output(`getelementptr i8, ptr {bits}, i64 {slot}`)
        self.lines.append(`    store atomic i8 1, ptr {address} monotonic, align 1`)

    fn cover_statement(self, node: Node) -> None:
        let sites = self.coverage_sites()
        if sites is FileSites:
            let slot = sites.statements.get(site_key(node.token), -1)
            if slot >= 0:
                self.cover_slot(slot.to_string())

    # The outcome of a decision: the first when `value` holds, and the second otherwise.
    fn cover_outcome(self, kind: string, node: Node, value: string, inverted: bool = false) -> None:
        let sites = self.coverage_sites()
        if sites is FileSites:
            let decision = sites.decisions.get(`{kind}:{site_key(node.token)}`)
            if decision is Decision:
                let first = decision.slot + (inverted ? 1 : 0)
                let second = decision.slot + (inverted ? 0 : 1)
                self.cover_slot(self.output(`select i1 {value}, i64 {first}, i64 {second}`))

    fn cover_condition(self, node: Node, value: string) -> None:
        let sites = self.coverage_sites()
        if sites is FileSites:
            let slot = sites.conditions.get(site_key(node.token), -1)
            if slot >= 0:
                self.cover_slot(slot.to_string())
                self.cover_outcome('condition', node, value)

    fn cover_arm(self, arm: Node) -> None:
        let sites = self.coverage_sites()
        if sites is FileSites:
            let slot = sites.arms.get(site_key(arm.token), -1)
            if slot >= 0:
                self.cover_slot(slot.to_string())
            let decision = sites.decisions.get(`arm:{site_key(arm.token)}`)
            if decision is Decision:
                self.cover_slot(decision.slot.to_string())

    # One outcome of a decision, where only that one can be reached.
    fn cover_entry(self, kind: string, node: Node, outcome: int64) -> None:
        let sites = self.coverage_sites()
        if sites is FileSites:
            let decision = sites.decisions.get(`{kind}:{site_key(node.token)}`)
            if decision is Decision:
                self.cover_slot((decision.slot + outcome).to_string())

    # `and` and `or` on a junction evaluate both operands, so there is nothing to skip. Only the
    # types show it, so the source map lists the decision until the expression is lowered.
    fn uncover_short(self, node: Node) -> None:
        let sites = self.coverage_sites()
        if sites is FileSites and node.token.kind in ['AND', 'OR']:
            let _ = sites.decisions.remove(`short:{site_key(node.token)}`)

    # The sources of a table run again in the process of each row, as in discovery, and are not counted.
    fn cover_source(self, node: Node, recording: bool) -> None:
        if (self.layouts.coverage is CoveragePlan and node.kind == 'VariableDeclaration' and
            (node.value.starts_with('.rows') or node.value.starts_with('.cases'))):
            self.native_declarations.set('sigil_coverage_record', 'declare void @sigil_coverage_record(i32)')
            self.lines.append(`    call void @sigil_coverage_record(i32 {recording ? 1 : 0})`)
