    fn check_record_storage(self, kind: string, token: Token) -> bool:
        let unsupported = self.records.unsupported_record_class(kind)
        if unsupported == '':
            return true
        self.error(token, 'E0381', `Record field cannot store '{self.records.shown(unsupported, source_types=true)}'`)
        return false

    fn check_specialized_copies(self) -> None:
        # Signatures precede their bodies. Propagate each pending use through
        # generic callers until the call that supplies the concrete type.
        # Growing recursive substitutions have already been rejected.
        let changed = true
        loop changed:
            changed := false
            for call in self.copy_calls:
                let caller = call.caller
                let target = call.target
                let tuples = target.tuple_copies.len()
                for index in call.tuples..tuples:
                    let template = self.records.substitute(target.tuple_copies.get(index), target.class_bindings)
                    let kind = self.records.substitute(template, call.bindings)
                    if kind.contains('$') and caller is Signature:
                        if not caller.tuple_copies.contains(kind):
                            caller.tuple_copies.append(kind)
                            changed := true
                    else:
                        let cycle = self.records.frozen_class_cycle(kind)
                        if cycle != '':
                            self.error(call.token, 'E0379', `Recursive class field involving '{cycle}'`)
                            return
                call.tuples := tuples
                let fields = target.stored_fields.len()
                for index in call.fields..fields:
                    let template = self.records.substitute(target.stored_fields.get(index), target.class_bindings)
                    let kind = self.records.substitute(template, call.bindings)
                    if kind.contains('$') and caller is Signature:
                        if not caller.stored_fields.contains(kind):
                            caller.stored_fields.append(kind)
                            changed := true
                    else if not self.check_record_storage(kind, call.token):
                        return
                call.fields := fields
