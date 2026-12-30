    # A suspension leaves the step function, so a value that was computed before
    # one is gone in the code after it. A number, a flag or the address of a
    # field of a heap object owns nothing: keep each one that another block
    # reads in the frame, and load it there. An address inside the frame moves
    # with a copy of the frame, so it stays. Other values that cross a
    # suspension fail the LLVM verification.
    fn spill_frame_scalars(self) -> None:
        let code: list[string] = []
        for chunk in self.lines:
            for line in chunk.split('\n'):
                code.append(line)
        let kinds: map[string, string] = {}
        let homes: map[string, int64] = {}
        let loaded: set[string] = {}
        let block: int64 = 0
        for line in code:
            if not line.starts_with(' '):
                block += 1
                continue
            let parts = line.split(' = ')
            if parts.len() < 2 or not parts.get(0).trim().starts_with('%'):
                continue
            let kind = scalar_result(parts.get(1))
            if parts.get(1).starts_with('load ptr, '):
                loaded.add(parts.get(0).trim())
            if parts.get(1).starts_with('getelementptr '):
                let base = parts.get(1).split(', ptr ')
                if base.len() > 1 and base.get(1).split(',').get(0) in loaded:
                    kind := 'ptr'
            if kind != '':
                kinds.set(parts.get(0).trim(), kind)
                homes.set(parts.get(0).trim(), block)
        let crossing: set[string] = {}
        block := 0
        for line in code:
            if not line.starts_with(' '):
                block += 1
            else if not line.contains(' = phi '):
                for name in local_names(line):
                    if kinds.contains(name) and homes.get(name, block) != block:
                        crossing.add(name)
        if crossing.len() == 0:
            return
        let output: list[string] = []
        for line in code:
            let parts = line.split(' = ')
            let defined = parts.len() >= 2 ? parts.get(0).trim() : ''
            let rewritten = line
            if line.starts_with(' ') and not line.contains(' = phi '):
                let used: set[string] = {}
                for name in local_names(line):
                    if name != defined and name in crossing and name not in used:
                        used.add(name)
                        let kind = kinds.get(name, '')
                        let value = self.output(`load {kind}, ptr {spill_slot(name)}`)
                        output.append(self.lines.get(self.lines.len() - 1))
                        rewritten := replace_local(rewritten, name, value)
            output.append(rewritten)
            if defined in crossing:
                let kind = kinds.get(defined, '')
                self.allocations.append(`    {spill_slot(defined)} = alloca {kind}`)
                output.append(`    store {kind} {defined}, ptr {spill_slot(defined)}`)
        self.lines := output
