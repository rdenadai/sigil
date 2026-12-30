    # Deep multi-argument types can place the next constructor in any slot.
    # Resolve those children before each parent, retaining the argument order,
    # source tokens, array lengths and effect lists used by annotation.
    fn deep_annotation(self, root: Node, parameters: list[string], aliases: map[string, string],
                       self_type: string) -> Result[string, AnalysisIssue]:
        let parents = [root]
        let arguments: list[list[Node]] = [[]]
        loop:
            let level = parents.len() - 1
            let parent = parents.get(level)
            let parts = arguments.get(level)
            if parts.len() < parent.children.len():
                let child = parent.children.get(parts.len())
                if child.kind in ['TypeAnnotation', 'TypeNamedArgument', 'TypeRowField'] and child.children.len() > 0:
                    parents.append(child)
                    arguments.append([])
                else:
                    parts.append(child)
                continue
            let folded = Node(parent.kind, parent.value, parent.token, parts)
            if parent.kind in ['TypeNamedArgument', 'TypeRowField']:
                # Retain field and binding names with their folded argument.
                let _ = parents.pop()
                let _ = arguments.pop()
                arguments.get(level - 1).append(folded)
                continue
            let kind = try self.annotation(folded, parameters, aliases, self_type)
            if level == 0:
                return Ok(kind)
            let _ = parents.pop()
            let _ = arguments.pop()
            arguments.get(level - 1).append(Node('ResolvedArgument', kind, parent.token, []))
