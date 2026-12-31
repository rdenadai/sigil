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

    # Whether every value is still there where it is read. LLVM rejects a read
    # that a path from the entry reaches without passing the definition, as a
    # resumption does for a value that the spills cannot keep.
    fn frame_values_dominate(self) -> bool:
        let code: list[string] = []
        for chunk in self.lines:
            for line in chunk.split('\n'):
                if line.trim() != '':
                    code.append(line)
        let labels: map[string, int64] = {}
        let homes: map[string, int64] = {}
        let block: int64 = 0
        for line in code:
            if not line.starts_with(' '):
                block += 1
                labels.set(line.split(':').get(0), block)
                continue
            let parts = line.split(' = ')
            if parts.len() >= 2 and parts.get(0).trim().starts_with('%'):
                homes.set(parts.get(0).trim(), block)
        let successors: list[list[int64]] = []
        for _ in 0..(block + 1):
            let empty: list[int64] = []
            successors.append(empty)
        # The switch of the step function, which is written around these lines,
        # enters the first block and every resumption.
        let entries: list[int64] = [0]
        for name, target in labels:
            if name.starts_with('cps_state'):
                entries.append(target)
        block := 0
        for line in code:
            if not line.starts_with(' '):
                block += 1
                continue
            let targets = line.split('label %')
            for index in 1..targets.len():
                let name = local_names(`%{targets.get(index)}`).get(0)
                let target = labels.get(name.replace('%', ''), -1)
                if target >= 0:
                    successors.get(block).append(target)
        # The blocks that the entry reaches without each definition block.
        let around: map[string, set[int64]] = {}
        block := 0
        for line in code:
            if not line.starts_with(' '):
                block += 1
                continue
            let phi = line.contains(' = phi ')
            let reads: list[string] = []
            let sites: list[int64] = []
            if phi:
                let incoming = line.split('[ ')
                for index in 1..incoming.len():
                    let pair = incoming.get(index).split(', %')
                    if pair.len() == 2:
                        reads.append(pair.get(0).trim())
                        sites.append(labels.get(pair.get(1).split(' ').get(0), 0))
            else:
                for name in local_names(line):
                    reads.append(name)
                    sites.append(block)
            for index in 0..reads.len():
                let home = homes.get(reads.get(index), -1)
                let site = sites.get(index)
                if home < 0 or home == site:
                    continue
                let key = `{home}`
                if not around.contains(key):
                    around.set(key, reached_blocks(successors, entries, home))
                if site in around.get(key, {}):
                    return false
        return true
