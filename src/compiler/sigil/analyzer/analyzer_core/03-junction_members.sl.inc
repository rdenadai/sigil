    fn junction_member_type(self, node: Node, receiver: string, member: Node, depth: int64) -> string:
        if depth >= 32:
            self.skip(member.token)
            return ''
        if self.records.junction(receiver):
            let results: list[string] = []
            for child in self.records.arguments(receiver):
                let inferred = self.junction_member_type(node, child, member, depth + 1)
                if inferred == '':
                    return ''
                if self.records.holds_task(inferred):
                    return self.junction_task_error(member.token)
                results.append(inferred)
            return self.records.apply_type(self.records.base(receiver), results)
        let layout = self.classes.get(self.records.base(receiver))
        if layout is ClassLayout:
            return self.class_member(node, layout, member, -1, receiver_kind=receiver)
        return self.value_member(node, receiver, member, -1)
