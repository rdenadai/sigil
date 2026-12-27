    fn class_value(self, kind: string) -> Operand:
        let label = `.sigil.class.value.{encoding.hex(encoding.utf8(kind))}`
        self.native_declarations.set(label, `@{label} = private constant i8 0`)
        return Operand { kind: kind, value: `@{label}` }

    fn check_decorator_value(self, failed: string, node: Node, reason: string, message: string) -> None:
        self.constants.set(reason, message)
        let label = self.next_label()
        self.lines.append(`    br i1 {failed}, label %decorator_bad{label}, label %decorator_ready{label}`)
        self.lines.append(`decorator_bad{label}:`)
        self.trap(reason, node.token)
        self.lines.append(`decorator_ready{label}:`)
