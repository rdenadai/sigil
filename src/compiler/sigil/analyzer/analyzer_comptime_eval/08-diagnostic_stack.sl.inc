    fn call_group(self, name: string, count: int64) -> string:
        let label = `'{name}'`
        return count == 1 ? label : `{label} ({count} calls)`

    fn note_call_trace(self, problem: ConstantProblem) -> ConstantProblem:
        if problem.stack_noted or problem.code not in ['E0408', 'E0409'] or self.call_trace.len() == 0:
            return problem
        let names: list[string] = []
        let index = self.call_trace.len() - 1
        let current = self.call_trace.get(index)
        let count: int64 = 0
        loop index >= 0:
            let name = self.call_trace.get(index)
            if name != current:
                names.append(self.call_group(current, count))
                current := name
                count := 0
            count += 1
            index -= 1
        names.append(self.call_group(current, count))
        let shown: list[string] = []
        if names.len() > 8:
            for group in 0..7:
                shown.append(names.get(group))
            shown.append('...')
            shown.append(names.get(names.len() - 1))
        else:
            shown := names
        let trace = ''.join(['in ', ', called by '.join(shown)])
        return ConstantProblem { ...problem, stack_noted: true,
                                 note: problem.note == '' ? trace : `{problem.note}, {trace}` }
